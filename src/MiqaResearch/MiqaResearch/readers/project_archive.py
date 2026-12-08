"""Archive reads (#451, spec #449). `is_archived` is derived from the open ProjectArchive row."""
from django.contrib.auth import get_user_model
from django.db import models

from MiqaResearch.data.models import ProjectArchive, ProjectDataDeletion, ResearchProject

User = get_user_model()


async def is_project_archived(project: ResearchProject) -> bool:
    return await ProjectArchive.objects.filter(project=project, unarchived_at__isnull=True).aexists()


def is_project_archived_sync(project: ResearchProject) -> bool:
    return ProjectArchive.objects.filter(project=project, unarchived_at__isnull=True).exists()


async def is_project_writable(project: ResearchProject) -> bool:
    """False while the project is archived (ADR 0037)."""
    return not await is_project_archived(project)


async def get_open_archive(project: ResearchProject) -> ProjectArchive | None:
    return await (
        ProjectArchive.objects.filter(project=project, unarchived_at__isnull=True)
        .select_related("archived_by", "custodian").afirst())


async def is_archive_custodian(user, project_id) -> bool:
    """True when `user` is the Archive Custodian on the project's open archive row."""
    return await ProjectArchive.objects.filter(
        project_id=project_id, unarchived_at__isnull=True, custodian=user).aexists()


async def get_archive_history(project: ResearchProject) -> list[ProjectArchive]:
    """Every archive cycle, newest first."""
    queryset = ProjectArchive.objects.filter(project=project).select_related(
        "archived_by", "custodian", "unarchived_by").order_by("-archived_at")
    return [row async for row in queryset]


async def has_data_deletion_started(project: ResearchProject) -> bool:
    """True once any ProjectDataDeletion exists for the project, whatever its status (ADR 0038)."""
    return await ProjectDataDeletion.objects.filter(project=project).aexists()


async def get_custodian_candidates(project: ResearchProject) -> list:
    """Active users holding a role on the project, ordered by username."""
    queryset = User.objects.filter(
        is_active=True, researchprojectuserrolemap__project=project).distinct().order_by("username")
    return [user async for user in queryset]


async def is_valid_custodian(project: ResearchProject, user) -> bool:
    """An active user holding a role on the project."""
    return await User.objects.filter(
        pk=user.pk, is_active=True, researchprojectuserrolemap__project=project).aexists()


async def get_user_projects(user, *, archived: bool) -> list[ResearchProject]:
    """The projects the user holds a role on: archived ones only, or the active ones (the default list)."""
    queryset = ResearchProject.objects.filter(researchprojectuserrolemap__user=user).distinct()
    open_archives = ProjectArchive.objects.filter(project=models.OuterRef("pk"), unarchived_at__isnull=True)
    queryset = queryset.annotate(archived_now=models.Exists(open_archives)).filter(archived_now=archived)
    return [project async for project in queryset]
