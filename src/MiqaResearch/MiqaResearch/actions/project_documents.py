"""Writes for Project Documents (#457): create a Document, add an immutable Version, deprecate a Version
(irreversible), edit label/description/change note, change visibility, and the superuser-only hard delete.

Callers pre-validate field shapes. These functions enforce who may act (PI, Project Admin, staff, superusers
-- `readers.project_documents.can_manage_project_documents`) and the business rules that need a DB round trip.
Project Document actions are exempt from the Archived Project freeze (ADR 0037), so none of them calls
`require_project_writable`.
"""
from datetime import date

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from contract.constants.audit_log import (
    EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED,
    EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED,
    EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED,
)
from MiqaResearch.data.models import (
    AuditLog,
    ParticipantConsent,
    ParticipantInformationMapping,
    ProjectDocument,
    ProjectDocumentVersion,
    ResearchProject,
)
from MiqaResearch.readers.project_documents import can_manage_project_documents

from .etl._hashing import sha256_of_upload


class ProjectDocumentError(Exception):
    """Base for a business-rule violation raised by a Project Document action; a view catches it and
    surfaces the message as a form error rather than a 500."""


class ProjectDocumentPermissionDenied(ProjectDocumentError):
    """The user may not manage this project's Project Documents."""


class ProjectDocumentContentInvalid(ProjectDocumentError):
    """A Version needs exactly one of a file or non-blank Markdown text."""


class ProjectDocumentFileTooLarge(ProjectDocumentError):
    """The file exceeds settings.PROJECT_DOCUMENT_MAX_BYTES."""


class ProjectDocumentConflict(ProjectDocumentError):
    """The Document already has a Version with this valid-from date."""


class ProjectDocumentVersionAlreadyDeprecated(ProjectDocumentError):
    """Deprecation is irreversible and happens once."""


async def _require_manager(user, project_id) -> ResearchProject:
    project = await ResearchProject.objects.aget(pk=project_id)
    if not await can_manage_project_documents(user, project):
        raise ProjectDocumentPermissionDenied("You may not manage this project's documents.")
    return project


async def _audit(event_type, *, user, request, project, metadata):
    # Metadata carries identifiers only, never labels, text or filenames.
    await sync_to_async(AuditLog.objects.record)(
        event_type, user=user, request=request, project=project, metadata=metadata)


async def create_project_document(
        *, project, user, request, kind, label, description="", visible_to_roles=()) -> ProjectDocument:
    await _require_manager(user, project.id)
    document = await ProjectDocument.objects.acreate(
        project=project, kind=kind, label=label, description=description, created_by=user)
    if visible_to_roles:
        await document.visible_to_roles.aset(visible_to_roles)
    return document


async def add_document_version(
        *, document, user, request, valid_from: date, file=None, body_md="", reference="", change_note=""
) -> ProjectDocumentVersion:
    project = await _require_manager(user, document.project_id)
    has_text = bool(body_md.strip())
    if (file is None) == (not has_text):
        raise ProjectDocumentContentInvalid("Provide either a file or Markdown text, not both and not neither.")
    if file is not None and file.size > settings.PROJECT_DOCUMENT_MAX_BYTES:
        raise ProjectDocumentFileTooLarge(
            f"The file must be at most {settings.PROJECT_DOCUMENT_MAX_BYTES} bytes.")

    version = await sync_to_async(_create_version_locked)(
        document=document, user=user, valid_from=valid_from, file=file, body_md=body_md if has_text else "",
        reference=reference, change_note=change_note)
    await _audit(
        EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED, user=user, request=request, project=project,
        metadata={"project_document_id": str(document.id), "project_document_version_id": str(version.id)})
    return version


def _create_version_locked(*, document, user, valid_from, file, body_md, reference, change_note):
    file_fields = {}
    if file is not None:
        file_fields = {
            "original_filename": file.name, "content_type": getattr(file, "content_type", "") or "",
            "size": file.size, "sha256": sha256_of_upload(file),
        }
    with transaction.atomic():
        # Serialises concurrent uploads to one Document so numbers stay gapless and unique.
        locked = ProjectDocument.objects.select_for_update().get(pk=document.pk)
        if locked.versions.filter(valid_from=valid_from).exists():
            raise ProjectDocumentConflict(f"This document already has a version valid from {valid_from}.")
        number = (locked.versions.aggregate(latest=Max("number"))["latest"] or 0) + 1
        version = ProjectDocumentVersion(
            document=locked, number=number, valid_from=valid_from, body_md=body_md, reference=reference,
            change_note=change_note, uploaded_by=user, file=file if file is not None else "", **file_fields)
        version.save()
        return version


async def deprecate_document_version(*, version, user, request) -> ProjectDocumentVersion:
    project = await _require_manager(user, (await _document_of(version)).project_id)
    await sync_to_async(_deprecate_locked)(version, user)
    await _audit(
        EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED, user=user, request=request, project=project,
        metadata={"project_document_id": str(version.document_id), "project_document_version_id": str(version.id)})
    return version


def _deprecate_locked(version, user) -> None:
    with transaction.atomic():
        locked = ProjectDocumentVersion.objects.select_for_update().get(pk=version.pk)
        if locked.deprecated_at is not None:
            raise ProjectDocumentVersionAlreadyDeprecated("This version is already deprecated; this cannot be undone.")
        locked.deprecated_at = timezone.now()
        locked.deprecated_by = user
        locked.save(update_fields=["deprecated_at", "deprecated_by"])
    version.deprecated_at, version.deprecated_by = locked.deprecated_at, user


async def _document_of(version) -> ProjectDocument:
    return await ProjectDocument.objects.aget(pk=version.document_id)


async def update_document_details(*, document, user, request, label, description) -> ProjectDocument:
    await _require_manager(user, document.project_id)
    document.label = label
    document.description = description
    await document.asave(update_fields=["label", "description"])
    return document


async def update_version_change_note(*, version, user, request, change_note) -> ProjectDocumentVersion:
    await _require_manager(user, (await _document_of(version)).project_id)
    version.change_note = change_note
    await version.asave(update_fields=["change_note"])
    return version


async def set_document_visibility(*, document, user, request, roles) -> ProjectDocument:
    """Empty `roles` means every project member may see the Document."""
    project = await _require_manager(user, document.project_id)
    before = sorted([str(pk) async for pk in document.visible_to_roles.values_list("id", flat=True)])
    await document.visible_to_roles.aset(roles)
    after = sorted(str(role.id) for role in roles)
    await _audit(
        EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED, user=user, request=request, project=project,
        metadata={"project_document_id": str(document.id), "before_role_ids": before, "after_role_ids": after})
    return document


async def hard_delete_project_document(*, user, document) -> None:
    """Superuser-only (Django admin): removes a Document, all its Versions and their stored files."""
    _require_superuser(user)
    await sync_to_async(_hard_delete_locked)(document)


async def hard_delete_document_version(*, user, version) -> None:
    """Superuser-only (Django admin): removes one Version and its stored file."""
    _require_superuser(user)
    await sync_to_async(_hard_delete_locked)(version)


def _require_superuser(user) -> None:
    if not user.is_superuser:
        raise ProjectDocumentPermissionDenied("Only a superuser may hard-delete Project Documents.")


def _hard_delete_locked(record) -> None:
    with transaction.atomic():
        versions = [record] if isinstance(record, ProjectDocumentVersion) else list(record.versions.all())
        files = [version.file for version in versions if version.file]
        # Consent links and mappings PROTECT the Version (#460): detach them first.
        ParticipantConsent.objects.filter(participant_information_document_version__in=versions).update(
            participant_information_document_version=None)
        ParticipantInformationMapping.objects.filter(document_version__in=versions).delete()
        record.hard_delete()
        transaction.on_commit(lambda: [file.delete(save=False) for file in files])
