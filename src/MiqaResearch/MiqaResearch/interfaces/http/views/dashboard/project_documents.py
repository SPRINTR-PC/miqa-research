"""Project Settings > Documents section views (#458, spec #449): per-document detail swap, create/upload,
deprecate, and the authenticated download. Document actions are exempt from the Archived Project freeze (ADR 0037),
so nothing here checks archive state."""
from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import aget_object_or_404, render
from django.views.decorators.http import require_POST

from MiqaResearch.actions.project_documents import (
    ProjectDocumentError,
    ProjectDocumentPermissionDenied,
    add_document_version,
    create_project_document,
    deprecate_document_version,
)
from MiqaResearch.data.models import ProjectDocumentVersion, ResearchProjectRole
from MiqaResearch.readers.project_documents import can_view_project_document

from .htmx_auth import htmx_login_required
from .project import get_user_project_or_404, get_user_settings_project_or_404
from .project_document_context import (
    build_document_form,
    detail_context,
    documents_section_context,
    get_visible_document_or_none,
)
from .project_settings import _SECTIONS, SECTION_DOCUMENTS, SIDEBAR, TAB, _section_context
from .tabs import _htmx_tab_response

DETAIL_PANEL = "01_dashboard/_panel_project_document_detail.html"


async def _get_manager_project_or_404(request, project_id):
    """The Documents section is not part of the Custodian-only Settings tab (#455): a Custodian gets a 404."""
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.is_manager:
        raise Http404()
    return project, permissions


async def _documents_section_response(request, project, permissions, user, **kwargs):
    context = await _section_context(project, SECTION_DOCUMENTS, permissions, request=request)
    context |= await documents_section_context(user, project, **kwargs)
    return _htmx_tab_response(
        request, _SECTIONS[SECTION_DOCUMENTS][2], project, TAB, extra_context=context,
        with_sidebar=True, sidebar_template=SIDEBAR)


@htmx_login_required
async def project_document_detail(request, project_id, document_id):
    project, permissions = await _get_manager_project_or_404(request, project_id)
    user = await request.auser()
    document = await get_visible_document_or_none(user, project, document_id)
    if document is None:
        raise Http404()
    context = await detail_context(user, document, project)
    return render(request, DETAIL_PANEL, {"project": project} | context)


@require_POST
@htmx_login_required
async def project_document_create(request, project_id):
    """Creates a Document (when no existing one is chosen) and uploads its first/next Version."""
    project, permissions = await _get_manager_project_or_404(request, project_id)
    user = await request.auser()
    form = await build_document_form(user, project, request.POST, request.FILES)
    if not form.is_valid():
        return await _documents_section_response(request, project, permissions, user, document_form=form)

    data = form.cleaned_data
    try:
        if data["document"]:
            document = await get_visible_document_or_none(user, project, data["document"])
            if document is None:
                raise Http404()
        else:
            roles = [role async for role in ResearchProjectRole.objects.filter(id__in=data["visible_to_roles"])]
            document = await create_project_document(
                project=project, user=user, request=request, kind=data["kind"], label=data["label"],
                description=data["description"], visible_to_roles=roles)
        await add_document_version(
            document=document, user=user, request=request, valid_from=data["valid_from"],
            file=data["file"] or None, body_md=data["body_md"], reference=data["reference"],
            change_note=data["change_note"])
    except ProjectDocumentPermissionDenied:
        return HttpResponseForbidden()
    except ProjectDocumentError as error:
        return await _documents_section_response(
            request, project, permissions, user, document_form=form, documents_error=str(error))
    return await _documents_section_response(request, project, permissions, user, selected_document=document)


@require_POST
@htmx_login_required
async def project_document_deprecate(request, project_id, version_id):
    project, permissions = await _get_manager_project_or_404(request, project_id)
    user = await request.auser()
    version = await aget_object_or_404(
        ProjectDocumentVersion.objects.select_related("document"), pk=version_id, document__project=project)
    if not await can_view_project_document(user, version.document):
        raise Http404()
    error = None
    try:
        await deprecate_document_version(version=version, user=user, request=request)
    except ProjectDocumentPermissionDenied:
        return HttpResponseForbidden()
    except ProjectDocumentError as exc:
        error = str(exc)
    return await _documents_section_response(
        request, project, permissions, user, selected_document=version.document, documents_error=error)


async def project_document_version_download(request, project_id, version_id):
    """Authenticated download: visibility checked, always an attachment, `nosniff`, never inline, size-limited."""
    if not (await request.auser()).is_authenticated:
        raise Http404()
    project = await get_user_project_or_404(request, project_id)
    user = await request.auser()
    version = await aget_object_or_404(
        ProjectDocumentVersion.objects.select_related("document"), pk=version_id, document__project=project)
    if not version.file or not await can_view_project_document(user, version.document):
        raise Http404()
    if (version.size or 0) > settings.PROJECT_DOCUMENT_MAX_BYTES:
        return HttpResponse(status=413)

    opened = await sync_to_async(version.file.open)("rb")
    response = FileResponse(
        opened, as_attachment=True, filename=version.original_filename or f"document-{version.number}",
        content_type=version.content_type or "application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    return response
