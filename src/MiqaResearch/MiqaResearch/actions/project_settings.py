"""Project Settings writes (#450, spec #449)."""
from django.conf import settings

from MiqaResearch.data.models import ResearchProject


class ProjectNameTaken(Exception):
    """Another Research Project already has this display name."""


class ConsentProjectProtected(Exception):
    """The Consent Project is identified by name: it cannot be renamed, and no project can take its name."""


async def update_project_general(*, project: ResearchProject, name: str, description: str) -> ResearchProject:
    """Set display name and description. The name stays unique across projects."""
    consent_project = settings.TASK_CONSENT_RESEARCH_PROJECT_NAME
    if consent_project and name != project.name and consent_project in (name, project.name):
        raise ConsentProjectProtected(name)
    if await ResearchProject.objects.filter(name=name).exclude(pk=project.pk).aexists():
        raise ProjectNameTaken(name)
    project.name = name
    project.description = description
    await project.asave(update_fields=["name", "description"])
    return project
