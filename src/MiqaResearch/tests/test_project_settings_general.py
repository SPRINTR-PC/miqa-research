"""Project Settings General section (#450): editing name/description and reading the PI(s)."""
import pytest
from django.test import override_settings
from asgiref.sync import sync_to_async
from django.contrib.auth import get_user_model

from MiqaResearch.actions.project_settings import (
    ConsentProjectProtected,
    ProjectNameTaken,
    update_project_general,
)
from MiqaResearch.data.models import ResearchProject, ResearchProjectRole, ResearchProjectUserRoleMap
from MiqaResearch.readers.project_settings import get_project_pis

User = get_user_model()


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Alpha", description="old")


def _assign(user, project, role_name):
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)


@pytest.mark.django_db(transaction=True)
async def test_update_persists_name_and_description(project):
    await update_project_general(project=project, name="Beta", description="new text")

    stored = await ResearchProject.objects.aget(pk=project.pk)
    assert (stored.name, stored.description) == ("Beta", "new text")


@pytest.mark.django_db(transaction=True)
async def test_update_keeping_own_name_is_allowed(project):
    await update_project_general(project=project, name="Alpha", description="changed")

    assert (await ResearchProject.objects.aget(pk=project.pk)).description == "changed"


@pytest.mark.django_db(transaction=True)
async def test_update_to_another_projects_name_is_refused(project):
    await ResearchProject.objects.acreate(name="Taken", description="x")

    with pytest.raises(ProjectNameTaken):
        await update_project_general(project=project, name="Taken", description="new")

    assert (await ResearchProject.objects.aget(pk=project.pk)).name == "Alpha"


@pytest.mark.django_db(transaction=True)
async def test_get_project_pis_lists_only_pis_ordered_by_username(project):
    for username, role in [("zed", "PI"), ("amy", "PI"), ("bob", "Admin")]:
        await sync_to_async(_assign)(await User.objects.acreate(username=username), project, role)

    assert [user.username for user in await get_project_pis(project)] == ["amy", "zed"]


@pytest.mark.django_db(transaction=True)
async def test_the_consent_project_cannot_be_renamed(project):
    with override_settings(TASK_CONSENT_RESEARCH_PROJECT_NAME="Alpha"), pytest.raises(ConsentProjectProtected):
        await update_project_general(project=project, name="Renamed", description="x")

    assert (await ResearchProject.objects.aget(pk=project.pk)).name == "Alpha"


@pytest.mark.django_db(transaction=True)
async def test_the_consent_project_description_can_still_change(project):
    with override_settings(TASK_CONSENT_RESEARCH_PROJECT_NAME="Alpha"):
        await update_project_general(project=project, name="Alpha", description="new")

    assert (await ResearchProject.objects.aget(pk=project.pk)).description == "new"


@pytest.mark.django_db(transaction=True)
async def test_no_project_can_be_renamed_to_the_consent_project_name(project):
    with override_settings(TASK_CONSENT_RESEARCH_PROJECT_NAME="Consent"), pytest.raises(ConsentProjectProtected):
        await update_project_general(project=project, name="Consent", description="x")

    assert (await ResearchProject.objects.aget(pk=project.pk)).name == "Alpha"
