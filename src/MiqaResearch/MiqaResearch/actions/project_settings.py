"""Project Settings writes (#450, spec #449)."""
from MiqaResearch.data.models import ResearchProject


class ProjectNameTaken(Exception):
    """Another Research Project already has this display name."""


async def update_project_general(*, project: ResearchProject, name: str, description: str) -> ResearchProject:
    """Set display name and description. The name stays unique across projects."""
    if await ResearchProject.objects.filter(name=name).exclude(pk=project.pk).aexists():
        raise ProjectNameTaken(name)
    project.name = name
    project.description = description
    await project.asave(update_fields=["name", "description"])
    return project
