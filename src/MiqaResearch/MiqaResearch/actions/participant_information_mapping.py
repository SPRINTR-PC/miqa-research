"""Participant Information Mapping writes (#460, spec #449): map a source label to a participant-information Document
Version, remove a mapping, and keep `ParticipantConsent.participant_information_document_version` derived from the
mappings. Who may act: PI, Project Admin, staff, superusers (same as Project Documents). Frozen while archived."""
from collections import defaultdict

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import transaction

from contract.constants.audit_log import (
    EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_CHANGED,
    EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_REMOVED,
)
from contract.constants.project_document import PROJECT_DOCUMENT_KIND_PARTICIPANT_INFORMATION
from helpers.participant_information_label import normalise_participant_information_label
from MiqaResearch.actions.project_guard import require_project_writable
from MiqaResearch.data.models import (
    AuditLog,
    ParticipantConsent,
    ParticipantInformationMapping,
    ProjectDocument,
    ProjectDocumentVersion,
    ResearchProject,
)
from MiqaResearch.readers.participant_information_mapping import derive_document_version_id, get_mapping_lookup_sync
from MiqaResearch.readers.project_documents import can_manage_project_documents


class ParticipantInformationMappingError(Exception):
    """Base for a business-rule violation; a view surfaces the message as a form error."""


class ParticipantInformationMappingPermissionDenied(ParticipantInformationMappingError):
    pass


class ParticipantInformationMappingInvalid(ParticipantInformationMappingError):
    pass


def recompute_consent_links(project_id) -> int:
    """Derived data, so exempt from the freeze: sets each consent of the project to the Document Version its
    current `participant_information_version` maps to (null if unmapped). Returns how many consents changed."""
    lookup = get_mapping_lookup_sync(project_id)
    consents = ParticipantConsent.objects.filter(consent_type__research_project_id=project_id)
    raw_labels_by_target = defaultdict(list)
    for raw in (consents.exclude(participant_information_version__isnull=True)
                .values_list("participant_information_version", flat=True).distinct()):
        raw_labels_by_target[derive_document_version_id(lookup, raw)].append(raw)

    changed = consents.filter(participant_information_version__isnull=True).exclude(
        participant_information_document_version__isnull=True).update(participant_information_document_version=None)
    for target_id, raw_labels in raw_labels_by_target.items():
        changed += (
            consents.filter(participant_information_version__in=raw_labels)
            .exclude(participant_information_document_version_id=target_id)
            .update(participant_information_document_version_id=target_id))
    return changed


async def _require_manager(user, project: ResearchProject) -> None:
    if not await can_manage_project_documents(user, project):
        raise ParticipantInformationMappingPermissionDenied("You may not manage this project's consent linking.")


def _recompute_or_queue(project_id) -> tuple[int, bool]:
    """(consents updated inline, queued). Above the threshold a background job relinks after commit."""
    total = ParticipantConsent.objects.filter(consent_type__research_project_id=project_id).count()
    if total > settings.PARTICIPANT_INFORMATION_BULK_RECOMPUTE_THRESHOLD:
        from MiqaResearch.tasks.consent.recompute_consent_links import recompute_project_consent_links
        transaction.on_commit(lambda: recompute_project_consent_links.enqueue(project_id=str(project_id)))
        return 0, True
    return recompute_consent_links(project_id), False


def _save_mapping(project, user, label, version) -> tuple[ParticipantInformationMapping, int, bool]:
    with transaction.atomic():
        mapping, created = ParticipantInformationMapping.objects.update_or_create(
            project=project, source_label=label,
            defaults={"document_version": version, "updated_by": user},
            create_defaults={"document_version": version, "updated_by": user, "created_by": user})
        updated, queued = _recompute_or_queue(project.id)
    return mapping, updated, queued


def _delete_mapping(mapping) -> tuple[int, bool]:
    with transaction.atomic():
        ParticipantInformationMapping.objects.filter(pk=mapping.pk).delete()
        return _recompute_or_queue(mapping.project_id)


async def set_participant_information_mapping(
        *, project, user, request, source_label: str, document_version: ProjectDocumentVersion
) -> ParticipantInformationMapping:
    """Creates or changes the mapping for the (normalised) label and relinks the project's consents."""
    await require_project_writable(project)
    await _require_manager(user, project)
    label = normalise_participant_information_label(source_label)
    if not label:
        raise ParticipantInformationMappingInvalid("The source label may not be blank.")
    document = await _document_of(document_version)
    if document.project_id != project.id or document.kind != PROJECT_DOCUMENT_KIND_PARTICIPANT_INFORMATION:
        raise ParticipantInformationMappingInvalid(
            "Only participant information versions of this project can be mapped.")

    mapping, updated, queued = await sync_to_async(_save_mapping)(project, user, label, document_version)
    await sync_to_async(AuditLog.objects.record)(
        EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_CHANGED, user=user, request=request, project=project,
        metadata={"mapping_id": str(mapping.id), "project_document_version_id": str(document_version.id),
                  "consents_updated": updated, "queued": queued})
    return mapping


async def remove_participant_information_mapping(*, mapping, user, request) -> None:
    project = await ResearchProject.objects.aget(pk=mapping.project_id)
    await require_project_writable(project)
    await _require_manager(user, project)
    updated, queued = await sync_to_async(_delete_mapping)(mapping)
    await sync_to_async(AuditLog.objects.record)(
        EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_REMOVED, user=user, request=request, project=project,
        metadata={"mapping_id": str(mapping.id), "project_document_version_id": str(mapping.document_version_id),
                  "consents_updated": updated, "queued": queued})


async def _document_of(version: ProjectDocumentVersion):
    return await ProjectDocument.objects.aget(pk=version.document_id)
