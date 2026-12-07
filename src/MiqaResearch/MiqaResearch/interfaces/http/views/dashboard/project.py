from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import aget_object_or_404, render
from django.utils.translation import gettext

from MiqaResearch.data.models import ResearchProject
from MiqaResearch.readers.etl_permissions import EtlPermissions, get_etl_permissions
from MiqaResearch.readers.participant_consent_reader import (
    get_project_consent_count,
    get_project_consent_participant_count,
)
from MiqaResearch.readers.project_archive import is_project_archived
from MiqaResearch.readers.project_data_deletion import get_data_deleted_at
from MiqaResearch.readers.project_documents import list_visible_project_documents
from MiqaResearch.readers.project_settings_permissions import (
    ProjectSettingsPermissions,
    get_project_settings_permissions,
)
from MiqaResearch.readers.research_project_reader import get_project_connected_clinics


async def get_user_project_or_404(request, project_id):
    user = await request.auser()
    research_project = await aget_object_or_404(
        ResearchProject.objects.filter(researchprojectuserrolemap__user=user).distinct(),
        id=project_id,
    )
    # Drives whether the dashboard tablist offers the Project Settings tab (#450).
    research_project.show_settings_tab = (await get_project_settings_permissions(request, research_project)).can_view
    # Drives whether the tablist offers the read-only Documents tab (#459).
    research_project.show_documents_tab = bool(await list_visible_project_documents(user, research_project))
    # Drives the archived chip, banner and disabled controls (spec #449).
    research_project.is_archived = await is_project_archived(research_project)
    # "Data deleted on <date>" chip, derived from the ProjectDataDeletion record (#456).
    research_project.data_deleted_at = await get_data_deleted_at(research_project)
    return research_project


async def get_user_settings_project_or_404(request, project_id) -> tuple[ResearchProject, ProjectSettingsPermissions]:
    """Like `get_user_project_or_404`, narrowed to the Project Settings tab: a member who may not see it gets the same
    404 as a non-member."""
    research_project = await get_user_project_or_404(request, project_id)
    permissions = await get_project_settings_permissions(request, research_project)
    if not permissions.can_view:
        raise Http404()
    return research_project, permissions


async def get_user_etl_project_or_404(request, project_id) -> tuple[ResearchProject, EtlPermissions]:
    """Like `get_user_project_or_404`, narrowed to the ETL Pipelines tab: a user who is a project
    member but holds none of the ETL-visible roles gets the same 404 as a non-member -- the page
    doesn't exist for them, it isn't merely forbidden.
    """
    research_project = await get_user_project_or_404(request, project_id)
    permissions = await get_etl_permissions(request, research_project)
    if not permissions.can_view:
        raise Http404()
    return research_project, permissions


@login_required
async def project(request, project_id):
    research_project = await get_user_project_or_404(request, project_id)

    return render(
        request,
        "01_dashboard/project.html",
        {
            "project": research_project,
            "active_tab": "consent-statistics",
            "active_subtab": "consent-statistics-plots",
            "consent_counts": await get_project_consent_count(project=research_project),
            "participant_count": await get_project_consent_participant_count(project=research_project),
            "site_options": [{"value": 0, "label": gettext("All sites")}]
            + [
                {"value": clinic["clinic_id"], "label": clinic["clinic_name"]}
                for clinic in await get_project_connected_clinics(project_id=research_project.id)
            ],
        },
    )
