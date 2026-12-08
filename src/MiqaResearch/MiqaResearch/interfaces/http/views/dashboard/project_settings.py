"""Project Settings dashboard tab (#450, spec #449): ETL-style section sidebar swapped into one panel. Every view
resolves the project through `get_user_settings_project_or_404`, so a user who may not see the tab gets a 404."""
from django.http import Http404
from django.shortcuts import render
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from MiqaResearch.actions.project_archive import (
    ConsentProjectNotArchivable,
    CustodianRequired,
    InvalidCustodian,
    ProjectAlreadyArchived,
    ProjectNotArchived,
    UnarchiveBlocked,
    archive_project,
    unarchive_project,
    update_archive_settings,
)
from MiqaResearch.actions.project_data_deletion import (
    DataDeletionNotAllowed,
    DeletionNoteRequired,
    request_project_data_deletion,
)
from MiqaResearch.actions.project_settings import ConsentProjectProtected, ProjectNameTaken, update_project_general
from MiqaResearch.interfaces.http.forms.project_settings import (
    ProjectArchiveForm,
    ProjectArchiveSettingsForm,
    ProjectDataDeletionForm,
    ProjectGeneralForm,
    ProjectUnarchiveForm,
)
from MiqaResearch.readers import project_data_deletion as deletion_reader
from MiqaResearch.readers.project_archive import get_archive_history, get_custodian_candidates, get_open_archive
from MiqaResearch.readers.project_settings import get_project_pis

from .consent_linking_context import consent_linking_context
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
    SECTION_CONSENT: (_("Consent linking"), "shield-check", "01_dashboard/_panel_project_settings_consent.html"),
    SECTION_USERS: (_("Users & Roles"), "users", "01_dashboard/_panel_project_settings_users.html"),
    SECTION_GOALS: (_("Goals"), "target", "01_dashboard/_panel_project_settings_goals.html"),
}


def _section(request, permissions) -> str:
    """Managers fall back to General for an unknown section. The Custodian-only variant (#455) has the Archive
    section alone; any other section is a 404."""
    if not permissions.is_manager:
        if request.GET.get("section", SECTION_ARCHIVE) != SECTION_ARCHIVE:
            raise Http404()
        return SECTION_ARCHIVE
    section = request.GET.get("section", SECTION_GENERAL)
    return section if section in _SECTIONS else SECTION_GENERAL


def _block_messages():
    return {
        deletion_reader.BLOCK_NO_DATE: _("No Deletion Eligible Date is set, so the data cannot be deleted."),
        deletion_reader.BLOCK_DATE_NOT_REACHED: _("The Deletion Eligible Date has not been reached yet."),
        deletion_reader.BLOCK_RUN_OPEN: _("A data deletion is already running."),
        deletion_reader.BLOCK_NOT_ARCHIVED: _("The project is not archived."),
        deletion_reader.BLOCK_NOT_ALLOWED: _("Only the Archive Custodian or a Superuser may delete the data."),
    }


def _label(key, name, project):
    return _("Archive & retention") if key == SECTION_ARCHIVE and project.is_archived else name


async def _section_context(
        project, section, permissions, *, request=None, general_form=None, general_saved=False, archive_form=None,
        unarchive_form=None, archive_settings_form=None, archive_error=None, deletion_form=None,
        deletion_error=None, consent_error=None) -> dict:
    _name, _icon, panel = _SECTIONS[section]
    context = {
        "settings_section": section,
        "settings_section_label": _label(section, _name, project),
        "settings_section_panel": panel,
        "settings_sections": [
            (key, _label(key, name, project), icon) for key, (name, icon, _panel) in _SECTIONS.items()
            if permissions.is_manager or key == SECTION_ARCHIVE],
        "settings_permissions": permissions,
    }
    if section == SECTION_ARCHIVE:
        if permissions.is_manager:  # earlier cycles and their reasons are not for the Custodian-only viewer
            context["archive_history"] = await get_archive_history(project)
        context["open_archive"] = await get_open_archive(project)
        context["archive_error"] = archive_error
        if project.is_archived:
            open_archive = context["open_archive"]
            context["custodian_deactivated"] = bool(
                open_archive and not open_archive.custodian.is_active and permissions.can_see_custodian_warning)
            if permissions.can_edit_archive_settings and open_archive:
                context["archive_settings_form"] = archive_settings_form or ProjectArchiveSettingsForm(
                    custodians=await get_custodian_candidates(project),
                    current_date=open_archive.deletion_eligible_date,
                    initial={
                        "custodian": str(open_archive.custodian_id),
                        "deletion_eligible_date": open_archive.deletion_eligible_date,
                        "monitor_inclusion": project.monitor_inclusion})
            context["data_deleted_at"] = await deletion_reader.get_data_deleted_at(project)
            context["deletion_runs"] = await deletion_reader.get_data_deletion_runs(project)
            context["deletion_error"] = deletion_error
            if permissions.can_delete_data:
                decision = await deletion_reader.get_data_deletion_decision(await request.auser(), project)
                context["deletion_blocked"] = None if decision.allowed else _block_messages()[decision.reason]
                if decision.allowed:
                    context["deletion_counts"] = await deletion_reader.acount_project_data(project)
                    context["deletion_form"] = deletion_form or ProjectDataDeletionForm(project_name=project.name)
            if permissions.can_archive and not context["deletion_runs"]:
                context["unarchive_form"] = unarchive_form or ProjectUnarchiveForm()
        else:
            custodians = await get_custodian_candidates(project)
            context["archive_form"] = archive_form or ProjectArchiveForm(custodians=custodians)
    if section == SECTION_GENERAL:
        context["project_pis"] = await get_project_pis(project)
        context["general_form"] = general_form or ProjectGeneralForm(
            initial={"name": project.name, "description": project.description})
        context["general_saved"] = general_saved
    if section == SECTION_CONSENT:
        context |= await consent_linking_context(project, consent_error=consent_error)
    if section == SECTION_DOCUMENTS:
        user = await request.auser()
        selected = None
        if request.GET.get("document"):
            selected = await get_visible_document_or_none(user, project, request.GET["document"])
        context |= await documents_section_context(user, project, selected_document=selected)
    return context


@htmx_login_required
async def project_settings(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    context = await _section_context(project, _section(request, permissions), permissions, request=request)

    if _is_partial_request(request):
        return _htmx_tab_response(
            request, "01_dashboard/_panel_project_settings.html", project, TAB, extra_context=context)

    return render(request, "01_dashboard/project.html", {"project": project, "active_tab": TAB} | context)


@htmx_login_required
async def project_settings_content(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)

    if _is_partial_request(request):
        section = _section(request, permissions)
        context = await _section_context(project, section, permissions, request=request)
        return _htmx_tab_response(
            request, _SECTIONS[section][2], project, TAB, extra_context=context,
            with_sidebar=True, sidebar_template=SIDEBAR)

    return await project_settings(request, project_id)


@require_POST
@htmx_login_required
async def project_settings_general_update(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.can_edit_general:
        raise Http404()

    form = ProjectGeneralForm(request.POST)
    saved = False
    if form.is_valid():
        try:
            await update_project_general(
                project=project, name=form.cleaned_data["name"], description=form.cleaned_data["description"])
            saved = True
        except ProjectNameTaken:
            form.add_error("name", gettext("A project with this name already exists."))
        except ConsentProjectProtected:
            form.add_error("name", gettext("The Consent Project cannot be renamed, and no project can take its name."))

    context = await _section_context(
        project, SECTION_GENERAL, permissions, general_form=None if saved else form, general_saved=saved)
    return _htmx_tab_response(
        request, _SECTIONS[SECTION_GENERAL][2], project, TAB, extra_context=context,
        with_sidebar=True, sidebar_template=SIDEBAR)


async def _section_response(request, project, permissions, section, **context_kwargs):
    context = await _section_context(project, section, permissions, request=request, **context_kwargs)
    return _htmx_tab_response(
        request, _SECTIONS[section][2], project, TAB, extra_context=context,
        with_sidebar=True, sidebar_template=SIDEBAR)


@require_POST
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
        except InvalidCustodian:
            error = gettext("The Archive Custodian must be an active user with a role on the project.")
    return await _section_response(request, project, permissions, SECTION_ARCHIVE, archive_form=form, archive_error=error)


@require_POST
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
    return await _section_response(request, project, permissions, SECTION_ARCHIVE, unarchive_form=form, archive_error=error)


@require_POST
@htmx_login_required
async def project_settings_archive_settings(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.can_edit_archive_settings:
        raise Http404()

    open_archive = await get_open_archive(project)
    form = None
    error = None
    if open_archive is None:
        error = gettext("This project is not archived.")
    else:
        form = ProjectArchiveSettingsForm(
            request.POST, custodians=await get_custodian_candidates(project),
            current_date=open_archive.deletion_eligible_date)
        if form.is_valid():
            data = form.cleaned_data
            try:
                await update_archive_settings(
                    project=project, edited_by=await request.auser(), custodian=data["custodian"],
                    deletion_eligible_date=data["deletion_eligible_date"],
                    monitor_inclusion=data["monitor_inclusion"], request=request)
                project.monitor_inclusion = data["monitor_inclusion"]
                form = None
            except InvalidCustodian:
                error = gettext("The Archive Custodian must be an active user with a role on the project.")
    return await _section_response(
        request, project, permissions, SECTION_ARCHIVE, archive_settings_form=form, archive_error=error)


@require_POST
@htmx_login_required
async def project_settings_data_deletion(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.can_delete_data:
        raise Http404()

    form = ProjectDataDeletionForm(request.POST, project_name=project.name)
    error = None
    if form.is_valid():
        try:
            await request_project_data_deletion(
                project=project, requested_by=await request.auser(), note_md=form.cleaned_data["note_md"],
                request=request)
            form = None
        except DataDeletionNotAllowed as exc:
            form, error = None, _block_messages()[exc.reason]
        except DeletionNoteRequired:
            error = gettext("A note is required.")
    return await _section_response(
        request, project, permissions, SECTION_ARCHIVE, deletion_form=form, deletion_error=error)
