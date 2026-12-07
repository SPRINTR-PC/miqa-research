"""Archive and unarchive a Research Project (#451, spec #449, ADR 0037). Input is pre-validated by the form; the
actions enforce the business preconditions and write the audit event."""
import datetime

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from contract.constants.audit_log import (
    EVENT_TYPE_ARCHIVE_SETTINGS_CHANGED,
    EVENT_TYPE_PROJECT_ARCHIVED,
    EVENT_TYPE_PROJECT_UNARCHIVED,
)
from MiqaResearch.actions.project_deactivators import run_project_deactivators
from MiqaResearch.data.models import AuditLog, ProjectArchive, ResearchProject
from MiqaResearch.readers.project_archive import has_data_deletion_started, is_valid_custodian


class ProjectAlreadyArchived(Exception):
    """The project already has an open archive record."""


class ProjectNotArchived(Exception):
    """Unarchive of a project that is not archived."""


class CustodianRequired(Exception):
    """An archive needs an Archive Custodian."""


class InvalidCustodian(Exception):
    """The Custodian must be an active user holding a role on the project."""


class ConsentProjectNotArchivable(Exception):
    """The Consent Project feeds every other project's consent ETL and cannot be archived."""


class UnarchiveBlocked(Exception):
    """A data deletion has started; the archive can no longer be reversed."""


@sync_to_async
def _archive(*, project, archived_by, reason_md, custodian, deletion_eligible_date, monitor_inclusion, request):
    try:
        with transaction.atomic():
            row = ProjectArchive.objects.create(
                project=project, archived_by=archived_by, reason_md=reason_md, custodian=custodian,
                deletion_eligible_date=deletion_eligible_date)
            project.monitor_inclusion = monitor_inclusion
            project.save(update_fields=["monitor_inclusion"])
            run_project_deactivators(project)
            AuditLog.objects.record(
                EVENT_TYPE_PROJECT_ARCHIVED, user=archived_by, request=request, project=project,
                metadata={
                    "archive_id": str(row.pk), "custodian": custodian.pk, "monitor_inclusion": monitor_inclusion,
                    "deletion_eligible_date": deletion_eligible_date.isoformat() if deletion_eligible_date else None,
                })
    except IntegrityError:
        raise ProjectAlreadyArchived() from None
    return row


async def archive_project(
        *, project: ResearchProject, archived_by, reason_md: str, custodian,
        deletion_eligible_date: datetime.date | None, monitor_inclusion: bool, request=None) -> ProjectArchive:
    if custodian is None:
        raise CustodianRequired()
    if not await is_valid_custodian(project, custodian):
        raise InvalidCustodian()
    consent_project = settings.TASK_CONSENT_RESEARCH_PROJECT_NAME
    if consent_project and project.name == consent_project:
        raise ConsentProjectNotArchivable()
    return await _archive(
        project=project, archived_by=archived_by, reason_md=reason_md, custodian=custodian,
        deletion_eligible_date=deletion_eligible_date, monitor_inclusion=monitor_inclusion, request=request)


@sync_to_async
def _unarchive(*, project, unarchived_by, reason_md, request):
    with transaction.atomic():
        row = ProjectArchive.objects.select_for_update().filter(project=project, unarchived_at__isnull=True).first()
        if row is None:
            raise ProjectNotArchived()
        row.unarchived_at = timezone.now()
        row.unarchived_by = unarchived_by
        row.unarchive_reason_md = reason_md
        row.save(update_fields=["unarchived_at", "unarchived_by", "unarchive_reason_md"])
        AuditLog.objects.record(
            EVENT_TYPE_PROJECT_UNARCHIVED, user=unarchived_by, request=request, project=project,
            metadata={"archive_id": str(row.pk)})
    return row


async def unarchive_project(*, project: ResearchProject, unarchived_by, reason_md: str, request=None) -> ProjectArchive:
    if await has_data_deletion_started(project):
        raise UnarchiveBlocked()
    return await _unarchive(project=project, unarchived_by=unarchived_by, reason_md=reason_md, request=request)


def _settings_snapshot(row, monitor_inclusion) -> dict:
    return {
        "custodian": row.custodian_id,
        "deletion_eligible_date": row.deletion_eligible_date.isoformat() if row.deletion_eligible_date else None,
        "monitor_inclusion": monitor_inclusion,
    }


@sync_to_async
def _update_archive_settings(*, project, edited_by, custodian, deletion_eligible_date, monitor_inclusion, request):
    with transaction.atomic():
        row = ProjectArchive.objects.select_for_update().filter(project=project, unarchived_at__isnull=True).first()
        if row is None:
            raise ProjectNotArchived()
        before = _settings_snapshot(row, project.monitor_inclusion)
        row.custodian = custodian
        row.deletion_eligible_date = deletion_eligible_date
        row.save(update_fields=["custodian", "deletion_eligible_date"])
        project.monitor_inclusion = monitor_inclusion
        project.save(update_fields=["monitor_inclusion"])
        after = _settings_snapshot(row, monitor_inclusion)
        if before != after:
            AuditLog.objects.record(
                EVENT_TYPE_ARCHIVE_SETTINGS_CHANGED, user=edited_by, request=request, project=project,
                metadata={"archive_id": str(row.pk), "before": before, "after": after})
    return row


async def update_archive_settings(
        *, project: ResearchProject, edited_by, custodian, deletion_eligible_date: datetime.date | None,
        monitor_inclusion: bool, request=None) -> ProjectArchive:
    """Edit Custodian, Deletion Eligible Date and monitor flag of an archived project. Exempt from the archive freeze;
    the caller has checked `can_edit_archive_settings`. Audits only an actual change (before/after in metadata)."""
    if custodian is None:
        raise CustodianRequired()
    if not await is_valid_custodian(project, custodian):
        raise InvalidCustodian()
    return await _update_archive_settings(
        project=project, edited_by=edited_by, custodian=custodian, deletion_eligible_date=deletion_eligible_date,
        monitor_inclusion=monitor_inclusion, request=request)
