"""Template context for the Project Settings > Documents section (#458). Kept apart from the views so
`project_settings._section_context` can import it without a cycle."""
from datetime import date
from uuid import UUID

from MiqaResearch.data.models import ProjectDocument, ResearchProjectRole
from MiqaResearch.interfaces.http.forms.project_documents import ProjectDocumentVersionForm
from MiqaResearch.readers.project_documents import (
    can_manage_project_documents,
    can_view_project_document,
    get_document_overview,
    get_document_versions,
)


async def get_visible_document_or_none(user, project, document_id) -> ProjectDocument | None:
    """The Document if it belongs to `project` and `user` may see it, else None (callers answer 404)."""
    try:
        document = await ProjectDocument.objects.filter(project=project).aget(pk=UUID(str(document_id)))
    except (ValueError, ProjectDocument.DoesNotExist):
        return None
    return document if await can_view_project_document(user, document) else None


async def detail_context(user, document: ProjectDocument | None, project) -> dict:
    if document is None:
        return {"selected_document": None}
    return {
        "selected_document": document,
        "selected_document_versions": await get_document_versions(document, date.today()),
        "selected_document_roles": [name async for name in document.visible_to_roles.values_list("name", flat=True)],
        "documents_can_manage": await can_manage_project_documents(user, project),
    }


async def documents_section_context(
        user, project, *, selected_document=None, document_form=None, documents_error=None) -> dict:
    overview = await get_document_overview(user, project, date.today())
    can_manage = await can_manage_project_documents(user, project)
    context = {
        "document_rows": overview,
        "documents_can_manage": can_manage,
        "documents_error": documents_error,
    } | await detail_context(user, selected_document, project)
    if can_manage:
        role_choices = [(str(role.id), role.name) async for role in ResearchProjectRole.objects.order_by("name")]
        document_choices = [(str(row["document"].id), row["document"].label) for row in overview]
        context["document_form"] = document_form or ProjectDocumentVersionForm(
            document_choices=document_choices, role_choices=role_choices)
    return context


async def build_document_form(user, project, data=None, files=None) -> ProjectDocumentVersionForm:
    overview = await get_document_overview(user, project, date.today())
    role_choices = [(str(role.id), role.name) async for role in ResearchProjectRole.objects.order_by("name")]
    return ProjectDocumentVersionForm(
        data, files, document_choices=[(str(row["document"].id), row["document"].label) for row in overview],
        role_choices=role_choices)
