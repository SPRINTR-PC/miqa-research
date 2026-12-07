"""Archived Project data deletion (#456, spec #449, ADR 0038). `request_project_data_deletion` checks eligibility,
records the append-only ProjectDataDeletion row and queues the run; `run_project_data_deletion` deletes category by
category in FK-dependency order (readers.project_data_deletion.CATEGORIES). Every step deletes whatever is still in
scope, so a failed run is re-triggered as a new row and simply continues. Exempt from the archive freeze (ADR 0037)."""
import logging

from asgiref.sync import sync_to_async
from django.db import IntegrityError, transaction
from django.utils import timezone

from contract.constants.audit_log import (
    EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED,
    EVENT_TYPE_PROJECT_DATA_DELETION_FAILED,
    EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED,
)
from MiqaResearch.data.models import AuditLog, EtlJobInput, ProjectDataDeletion, ResearchProject
from MiqaResearch.data.models.project_data_deletion import (
    DELETION_STATUS_COMPLETED,
    DELETION_STATUS_FAILED,
    DELETION_STATUS_PENDING,
    DELETION_STATUS_RUNNING,
)
from MiqaResearch.readers.project_data_deletion import (
    BLOCK_RUN_OPEN,
    CATEGORIES,
    acount_project_data,
    category_scope,
    get_data_deletion_decision,
)
from MiqaResearch.tasks.etl_orchestrator.s3 import build_storage_client

logger = logging.getLogger(__name__)

BATCH_SIZE = 500


class DataDeletionNotAllowed(Exception):
    """The eligibility rules (ADR 0038) refuse this deletion; `reason` is a readers.project_data_deletion BLOCK_*."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class DeletionNoteRequired(Exception):
    """A deletion needs a note."""


def _batches(queryset):
    while True:
        batch = list(queryset[:BATCH_SIZE])
        if not batch:
            return
        yield batch


def _delete_rows(project, key) -> int:
    scope = category_scope(project, key)
    total = 0
    for batch in _batches(scope):
        scope.model._default_manager.filter(pk__in=[row.pk for row in batch]).delete()
        total += len(batch)
    return total


def _delete_files_then_rows(project, key, field_name) -> int:
    scope = category_scope(project, key)
    total = 0
    for batch in _batches(scope):
        for row in batch:
            field = getattr(row, field_name)
            if field:
                field.delete(save=False)
        scope.model._default_manager.filter(pk__in=[row.pk for row in batch]).delete()
        total += len(batch)
    return total


def _delete_dicom_files(project, key) -> int:
    return _delete_files_then_rows(project, key, "file")


def _delete_proms(project, key) -> int:
    return _delete_files_then_rows(project, key, "prom_form_file")


def _delete_annotations(project, key) -> int:
    """Versions of a chain protect their predecessor, so only chain heads (no successor) go each round."""
    scope = category_scope(project, key)
    total = 0
    for batch in _batches(scope.filter(successor__isnull=True)):
        scope.model._default_manager.filter(pk__in=[row.pk for row in batch]).delete()
        total += len(batch)
    return total + (_delete_annotations(project, key) if scope.exists() else 0)


def _delete_raw_copies(project, key) -> int:
    """Platform-held raw copies in each Binding's raw bucket. The key is cleared once the object is gone, so a
    re-run only touches what is left. A storage error fails the run."""
    scope = category_scope(project, key).select_related("job__binding__storage")
    clients, total = {}, 0
    for batch in _batches(scope):
        for job_input in batch:
            binding = job_input.job.binding
            client = clients.get(binding.storage_id) or clients.setdefault(
                binding.storage_id, build_storage_client(binding.storage))
            client.delete_object(Bucket=binding.raw_bucket, Key=job_input.raw_bucket_key)
            EtlJobInput.objects.filter(pk=job_input.pk).update(raw_bucket_key="")
            total += 1
    return total


def _delete_api_clients(project, key) -> int:
    scope = category_scope(project, key)
    count = scope.count()
    scope.delete()
    return count


def _delete_salt(project, key) -> int:
    count = category_scope(project, key).count()
    ResearchProject.objects.filter(pk=project.pk).update(dicom_hashuid_salt_key=None)
    return count


_DELETERS = {
    "annotations": _delete_annotations,
    "dicom_files": _delete_dicom_files,
    "proms": _delete_proms,
    "etl_raw_copies": _delete_raw_copies,
    "api_clients": _delete_api_clients,
    "pseudonymisation_salt": _delete_salt,
}


@sync_to_async
def _create_row(*, project, requested_by, note_md, planned_counts, request):
    try:
        with transaction.atomic():
            row = ProjectDataDeletion.objects.create(project=project, requested_by=requested_by, note_md=note_md)
            AuditLog.objects.record(
                EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED, user=requested_by, request=request, project=project,
                metadata={"deletion_id": str(row.pk), "counts": planned_counts})
    except IntegrityError:
        raise DataDeletionNotAllowed(BLOCK_RUN_OPEN) from None
    return row


async def request_project_data_deletion(
        *, project: ResearchProject, requested_by, note_md: str, request=None) -> ProjectDataDeletion:
    """Start (or re-trigger after a failure) the deletion of an archived project's data. The caller has validated
    the confirmation (typed name, irreversibility box); this enforces the eligibility rules and the note."""
    if not note_md.strip():
        raise DeletionNoteRequired()
    decision = await get_data_deletion_decision(requested_by, project)
    if not decision.allowed:
        raise DataDeletionNotAllowed(decision.reason)
    planned = {key: count for key, _label, count in await acount_project_data(project)}
    row = await _create_row(
        project=project, requested_by=requested_by, note_md=note_md, planned_counts=planned, request=request)
    await sync_to_async(_enqueue_run)(row.pk)
    return row


def _enqueue_run(deletion_id) -> None:
    from MiqaResearch.tasks.project_data_deletion import run_project_data_deletion_task
    run_project_data_deletion_task.enqueue(str(deletion_id))


def _finish(row, status, *, event_type, error="") -> None:
    row.status = status
    row.error = error
    row.finished_at = timezone.now()
    row.save(update_fields=["status", "error", "finished_at", "counts"])
    AuditLog.objects.record(
        event_type, user=row.requested_by, project=row.project,
        metadata={"deletion_id": str(row.pk), "counts": row.counts} | ({"error": error} if error else {}))


def run_project_data_deletion(deletion_id) -> ProjectDataDeletion:
    """Run one queued deletion to completion. A run that is not pending is left alone (idempotent re-delivery)."""
    with transaction.atomic():
        row = ProjectDataDeletion.objects.select_for_update().select_related("project", "requested_by").get(
            pk=deletion_id)
        if row.status != DELETION_STATUS_PENDING:
            return row
        row.status = DELETION_STATUS_RUNNING
        row.started_at = timezone.now()
        row.save(update_fields=["status", "started_at"])
    try:
        for key, _label, _scope in CATEGORIES:
            row.counts[key] = _DELETERS.get(key, _delete_rows)(row.project, key)
            row.save(update_fields=["counts"])
    except Exception as exc:
        logger.exception("Project data deletion %s failed", deletion_id)
        _finish(row, DELETION_STATUS_FAILED, event_type=EVENT_TYPE_PROJECT_DATA_DELETION_FAILED, error=repr(exc))
        return row
    _finish(row, DELETION_STATUS_COMPLETED, event_type=EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED)
    return row
