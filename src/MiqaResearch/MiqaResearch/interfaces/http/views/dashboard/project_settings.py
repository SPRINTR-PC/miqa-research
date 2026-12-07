"""Project Settings dashboard tab (#450, spec #449): ETL-style section sidebar swapped into one panel. Every view
resolves the project through `get_user_settings_project_or_404`, so a user who may not see the tab gets a 404."""
from django.http import Http404
from django.shortcuts import render
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from MiqaResearch.actions.project_archive import (
    ConsentProjectNotArchivable,
    CustodianRequired,
    ProjectAlreadyArchived,
    ProjectNotArchived,
    UnarchiveBlocked,
    archive_project,
    unarchive_project,
)
from MiqaResearch.actions.project_settings import ProjectNameTaken, update_project_general
from MiqaResearch.interfaces.http.forms.project_settings import (
    ProjectArchiveForm,
    ProjectGeneralForm,
    ProjectUnarchiveForm,
)
from MiqaResearch.readers.project_archive import get_archive_history, get_custodian_candidates, get_open_archive
from MiqaResearch.readers.project_settings import get_project_pis

from .htmx_auth import htmx_login_required
from .project import get_user_settings_project_or_404
from .project_document_context import documents_section_context, get_visible_document_or_none
from .tabs import _htmx_tab_response, _is_partial_request

TAB = "project-settings"
SIDEBAR = "01_dashboard/_project_settings_sidebar.html"

SECTION_GENERAL = "general"
SECTION_ARCHIVE = "archive"
SECTION_DOCUMENTS = "documents"
SECTION_CONSENT = "consent"
SECTION_USERS = "users"
SECTION_GOALS = "goals"
# key -> (sidebar label, icon, panel template)
_SECTIONS = {
    SECTION_GENERAL: (_("General"), "pencil", "01_dashboard/_panel_project_settings_general.html"),
    SECTION_ARCHIVE: (_("Archive"), "folder-kanban", "01_dashboard/_panel_project_settings_archive.html"),
    SECTION_DOCUMENTS: (_("Documents"), "scroll-text", "01_dashboard/_panel_project_settings_documents.html"),
    SECTION_CONSENT: (_("Consent linking"), "shield-check", "01_dashboard/_panel_project_settings_stub.html"),
    SECTION_USERS: (_("Users & Roles"), "users", "01_dashboard/_panel_project_settings_users.html"),
    SECTION_GOALS: (_("Goals"), "target", "01_dashboard/_panel_project_settings_goals.html"),
}


def _section(request) -> str:
    section = request.GET.get("section", SECTION_GENERAL)
    return section if section in _SECTIONS else SECTION_GENERAL


def _label(key, name, project):
    return _("Archive & retention") if key == SECTION_ARCHIVE and project.is_archived else name


async def _section_context(
        project, section, *, request=None, general_form=None, general_saved=False, archive_form=None,
        unarchive_form=None, archive_error=None) -> dict:
    _name, _icon, panel = _SECTIONS[section]
    context = {
        "settings_section": section,
        "settings_section_label": _label(section, _name, project),
        "settings_section_panel": panel,
        "settings_sections": [
            (key, _label(key, name, project), icon) for key, (name, icon, _panel) in _SECTIONS.items()],
    }
    if section == SECTION_ARCHIVE:
        context["archive_history"] = await get_archive_history(project)
        context["open_archive"] = await get_open_archive(project)
        context["archive_error"] = archive_error
        if project.is_archived:
            context["unarchive_form"] = unarchive_form or ProjectUnarchiveForm()
        else:
            custodians = await get_custodian_candidates(project)
            context["archive_form"] = archive_form or ProjectArchiveForm(custodians=custodians)
    if section == SECTION_GENERAL:
        context["project_pis"] = await get_project_pis(project)
        context["general_form"] = general_form or ProjectGeneralForm(
            initial={"name": project.name, "description": project.description})
        context["general_saved"] = general_saved
    if section == SECTION_DOCUMENTS:
        user = await request.auser()
        selected = None
        if request.GET.get("document"):
            selected = await get_visible_document_or_none(user, project, request.GET["document"])
        context |= await documents_section_context(user, project, selected_document=selected)
    return context


@htmx_login_required
async def project_settings(request, project_id):
    project, _permissions = await get_user_settings_project_or_404(request, project_id)
    context = await _section_context(project, _section(request), request=request)

    if _is_partial_request(request):
        return _htmx_tab_response(
            request, "01_dashboard/_panel_project_settings.html", project, TAB, extra_context=context)

    return render(request, "01_dashboard/project.html", {"project": project, "active_tab": TAB} | context)


@htmx_login_required
async def project_settings_content(request, project_id):
    project, _permissions = await get_user_settings_project_or_404(request, project_id)

    if _is_partial_request(request):
        section = _section(request)
        context = await _section_context(project, section, request=request)
        return _htmx_tab_response(
            request, _SECTIONS[section][2], project, TAB, extra_context=context,
            with_sidebar=True, sidebar_template=SIDEBAR)

    return await project_settings(request, project_id)


@htmx_login_required
async def project_settings_general_update(request, project_id):
    project, _permissions = await get_user_settings_project_or_404(request, project_id)

    form = ProjectGeneralForm(request.POST)
    saved = False
    if form.is_valid():
        try:
            await update_project_general(
                project=project, name=form.cleaned_data["name"], description=form.cleaned_data["description"])
            saved = True
        except ProjectNameTaken:
            form.add_error("name", gettext("A project with this name already exists."))

    context = await _section_context(
        project, SECTION_GENERAL, general_form=None if saved else form, general_saved=saved)
    return _htmx_tab_response(
        request, _SECTIONS[SECTION_GENERAL][2], project, TAB, extra_context=context,
        with_sidebar=True, sidebar_template=SIDEBAR)


async def _section_response(request, project, section, **context_kwargs):
    context = await _section_context(project, section, **context_kwargs)
    return _htmx_tab_response(
        request, _SECTIONS[section][2], project, TAB, extra_context=context,
        with_sidebar=True, sidebar_template=SIDEBAR)


@htmx_login_required
async def project_settings_archive(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.can_archive:
        raise Http404()

    form = ProjectArchiveForm(request.POST, custodians=await get_custodian_candidates(project))
    error = None
    if form.is_valid():
        data = form.cleaned_data
        try:
            await archive_project(
                project=project, archived_by=await request.auser(), reason_md=data["reason_md"],
                custodian=data["custodian"], deletion_eligible_date=data["deletion_eligible_date"],
                monitor_inclusion=data["monitor_inclusion"], request=request)
            project.is_archived = True
            form = None
        except ProjectAlreadyArchived:
            project.is_archived = True
            form, error = None, gettext("This project is already archived.")
        except ConsentProjectNotArchivable:
            error = gettext("The Consent Project cannot be archived: every project's consent ETL depends on it.")
        except CustodianRequired:
            error = gettext("An Archive Custodian is required.")
    return await _section_response(request, project, SECTION_ARCHIVE, archive_form=form, archive_error=error)


@htmx_login_required
async def project_settings_unarchive(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.can_archive:
        raise Http404()

    form = ProjectUnarchiveForm(request.POST)
    error = None
    if form.is_valid():
        try:
            await unarchive_project(
                project=project, unarchived_by=await request.auser(), reason_md=form.cleaned_data["reason_md"],
                request=request)
            project.is_archived = False
            form = None
        except ProjectNotArchived:
            project.is_archived = False
            form, error = None, gettext("This project is not archived.")
        except UnarchiveBlocked:
            error = gettext("The project's data deletion has started; it can no longer be unarchived.")
    return await _section_response(request, project, SECTION_ARCHIVE, unarchive_form=form, archive_error=error)
