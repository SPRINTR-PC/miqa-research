"""Project Document reads (#457): the Document Version in force on a date, who may see a Document, and who may
manage Documents. Views and actions must go through these instead of re-deriving the rules."""
from datetime import date

from django.db.models import Q

from MiqaResearch.data.models import (
    ProjectDocument,
    ProjectDocumentVersion,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)
from MiqaResearch.readers.project_archive import is_archive_custodian
from MiqaResearch.readers.project_settings_permissions import PROJECT_SETTINGS_ROLES

PROJECT_DOCUMENT_MANAGE_ROLES = PROJECT_SETTINGS_ROLES


async def get_version_in_force(document: ProjectDocument, on_date: date) -> ProjectDocumentVersion | None:
    """Latest `valid_from` <= `on_date` among versions not deprecated on that date (deprecated_at null or
    after it). Upload order is irrelevant, so a backdated version slots in by its valid-from."""
    return await (
        document.versions
        .filter(valid_from__lte=on_date)
        .filter(Q(deprecated_at__isnull=True) | Q(deprecated_at__date__gt=on_date))
        .order_by("-valid_from")
        .afirst()
    )


async def _user_role_names(user, project_id) -> set[str]:
    return {
        name async for name in ResearchProjectUserRoleMap.objects
        .filter(user=user, project_id=project_id).values_list("role__name", flat=True)
    }


async def can_manage_project_documents(user, project: ResearchProject) -> bool:
    """PI, Project Admin, staff and superusers create documents, upload and deprecate versions, and change
    visibility. Staff and superusers need no role on the project."""
    if user.is_superuser or user.is_staff:
        return True
    return bool((await _user_role_names(user, project.id)).intersection(PROJECT_DOCUMENT_MANAGE_ROLES))


async def can_view_project_document(user, document: ProjectDocument) -> bool:
    """Empty `visible_to_roles` means every project member. PI, Project Admin, staff, superusers and the
    Archive Custodian always see everything."""
    if user.is_superuser or user.is_staff:
        return True
    role_names = await _user_role_names(user, document.project_id)
    if role_names.intersection(PROJECT_DOCUMENT_MANAGE_ROLES):
        return True
    if await is_archive_custodian(user, document.project_id):
        return True
    if not role_names:
        return False
    allowed = {name async for name in document.visible_to_roles.values_list("name", flat=True)}
    return not allowed or bool(role_names & allowed)


async def list_visible_project_documents(user, project: ResearchProject) -> list[ProjectDocument]:
    return [
        document async for document in ProjectDocument.objects.filter(project=project)
        if await can_view_project_document(user, document)
    ]


async def get_document_overview(user, project: ResearchProject, on_date: date) -> list[dict]:
    """One row per Document the user may see: the Document, the Version in force on `on_date` (or None) and the
    names of the roles it is restricted to (empty = all project members)."""
    return [
        {
            "document": document,
            "in_force": await get_version_in_force(document, on_date),
            "visible_to": [name async for name in document.visible_to_roles.values_list("name", flat=True)],
        }
        for document in await list_visible_project_documents(user, project)
    ]


async def get_document_versions(document: ProjectDocument, on_date: date) -> list[dict]:
    """All Versions of one Document, newest valid-from first, each flagged `in_force`."""
    in_force = await get_version_in_force(document, on_date)
    return [
        {"version": version, "in_force": in_force is not None and version.pk == in_force.pk}
        async for version in document.versions.select_related("uploaded_by", "deprecated_by")
    ]


async def get_project_document_version(project: ResearchProject, version_id) -> ProjectDocumentVersion | None:
    """The Version (with its Document) when it belongs to `project`, else None."""
    return await ProjectDocumentVersion.objects.select_related("document").filter(
        pk=version_id, document__project=project).afirst()


async def list_roles_by_ids(role_ids) -> list[ResearchProjectRole]:
    return [role async for role in ResearchProjectRole.objects.filter(id__in=role_ids)]
