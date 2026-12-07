"""Django admin shows an archived banner on the Research Project change page; it never blocks (ADR 0037)."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from MiqaResearch.data.models import ProjectArchive, ResearchProject

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def root():
    return User.objects.create_superuser(username="root", password="pw")


@pytest.fixture
def admin_client(root):
    client = Client()
    client.force_login(root)
    return client


def _change_url(project):
    return reverse("admin:data_researchproject_change", args=[project.pk])


def test_archived_project_change_page_shows_the_banner(admin_client, root):
    project = ResearchProject.objects.create(name="Frozen", description="")
    ProjectArchive.objects.create(project=project, archived_by=root, reason_md="r", custodian=root)

    response = admin_client.get(_change_url(project))

    assert response.status_code == 200
    assert "admin-archived-banner" in response.content.decode()


def test_active_project_change_page_has_no_banner(admin_client):
    project = ResearchProject.objects.create(name="Live", description="")

    assert "admin-archived-banner" not in admin_client.get(_change_url(project)).content.decode()
