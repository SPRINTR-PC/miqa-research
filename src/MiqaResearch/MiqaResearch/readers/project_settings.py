"""Project Settings reads (#450, spec #449)."""
from django.contrib.auth import get_user_model

from contract.constants.research_project_role import PROJECT_ROLE_PI
from MiqaResearch.data.models import ResearchProject

User = get_user_model()


async def get_project_pis(project: ResearchProject) -> list:
    """The project's PI(s), from the role map (the single source of truth), ordered by username."""
    queryset = User.objects.filter(
        researchprojectuserrolemap__project=project,
        researchprojectuserrolemap__role__name=PROJECT_ROLE_PI,
    ).distinct().order_by("username")
    return [user async for user in queryset]
