"""Read-only Documents dashboard tab (#459, spec #449). Open to any project member who may see at least one
Document; everyone else gets the 404 of a missing tab. Reads go through `readers/project_documents`, so visibility is
never re-derived here. Document reads are exempt from the archive freeze (ADR 0037): works on archived projects."""
from datetime import date

from django.http import Http404
from django.shortcuts import render

from MiqaResearch.readers.project_documents import get_document_overview

from .htmx_auth import htmx_login_required
from .project import get_user_project_or_404
from .project_document_context import detail_context, get_visible_document_or_none
from .tabs import _htmx_tab_response, _is_partial_request

TAB = "documents"
PANEL = "01_dashboard/_panel_documents.html"


@htmx_login_required
async def documents_tab(request, project_id):
    project = await get_user_project_or_404(request, project_id)
    user = await request.auser()
    rows = await get_document_overview(user, project, date.today())
    if not rows:
        raise Http404()

    selected = None
    if request.GET.get("document"):
        selected = await get_visible_document_or_none(user, project, request.GET["document"])
    # Read-only: `detail_context` flags manage rights, which this tab never offers.
    context = {"document_rows": rows} | await detail_context(user, selected, project) | {"documents_can_manage": False}

    if _is_partial_request(request):
        return _htmx_tab_response(request, PANEL, project, TAB, extra_context=context)
    return render(request, "01_dashboard/project.html", {"project": project, "active_tab": TAB} | context)
