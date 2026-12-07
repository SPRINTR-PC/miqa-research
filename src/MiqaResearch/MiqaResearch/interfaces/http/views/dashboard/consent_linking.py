"""Project Settings > Consent linking views (#461, spec #449): create, change or remove the Participant Information
Mapping of one source label. The actions own the freeze and the permission check; the view surfaces their errors."""
from django.http import Http404
from django.utils.translation import gettext
from django.views.decorators.http import require_POST

from helpers.participant_information_label import normalise_participant_information_label
from MiqaResearch.actions.participant_information_mapping import (
    ParticipantInformationMappingError,
    remove_participant_information_mapping,
    set_participant_information_mapping,
)
from MiqaResearch.actions.project_guard import ProjectArchived
from MiqaResearch.data.models import ParticipantInformationMapping
from MiqaResearch.interfaces.http.forms.project_settings import ParticipantInformationMappingForm
from MiqaResearch.readers.participant_information_mapping import list_mappable_versions

from .htmx_auth import htmx_login_required
from .project import get_user_settings_project_or_404
from .project_settings import _SECTIONS, SECTION_CONSENT, SIDEBAR, TAB, _section_context
from .tabs import _htmx_tab_response


async def _apply(request, project, form, versions) -> str | None:
    """Sets (version chosen) or removes (unmapped chosen) the mapping; returns an error message or None."""
    user = await request.auser()
    label, version = form.cleaned_data["label"], versions.get(form.cleaned_data["version"])
    try:
        if version is not None:
            await set_participant_information_mapping(
                project=project, user=user, request=request, source_label=label, document_version=version)
            return None
        mapping = await ParticipantInformationMapping.objects.filter(
            project=project, source_label=normalise_participant_information_label(label)).afirst()
        if mapping is not None:
            await remove_participant_information_mapping(mapping=mapping, user=user, request=request)
    except ProjectArchived:
        return gettext("This project is archived and read-only.")
    except ParticipantInformationMappingError as exc:
        return str(exc)
    return None


@require_POST
@htmx_login_required
async def project_settings_consent_mapping(request, project_id):
    project, permissions = await get_user_settings_project_or_404(request, project_id)
    if not permissions.is_manager:
        raise Http404()  # the Custodian-only variant has the Archive section alone

    versions = {str(version.id): version for version in await list_mappable_versions(project)}
    form = ParticipantInformationMappingForm(request.POST, version_choices=[(key, key) for key in versions])
    if form.is_valid():
        error = await _apply(request, project, form, versions)
    else:
        error = "; ".join(message for errors in form.errors.values() for message in errors)

    context = await _section_context(project, SECTION_CONSENT, permissions, request=request, consent_error=error)
    return _htmx_tab_response(
        request, _SECTIONS[SECTION_CONSENT][2], project, TAB, extra_context=context,
        with_sidebar=True, sidebar_template=SIDEBAR)
