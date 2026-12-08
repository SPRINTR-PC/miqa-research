"""
Project Settings dashboard tab (#450, spec #449): ETL-style section sidebar (`?section=`, htmx, push-url), visibility
per role, and the General section. Driven through the real views, as test_dashboard_etl_pipelines_tab.py is.
"""
import re

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from MiqaResearch.data.models import ResearchProject, ResearchProjectRole, ResearchProjectUserRoleMap

User = get_user_model()

SECTIONS = ["general", "archive", "documents", "consent", "users", "goals"]
SECTION_LABEL = {
    "general": "General", "archive": "Archive", "documents": "Documents", "consent": "Consent linking",
    "users": "Users &amp; Roles", "goals": "Goals",
}
HTMX = {"HTTP_HX_REQUEST": "true"}
HISTORY_RESTORE = {"HTTP_HX_REQUEST": "true", "HTTP_HX_HISTORY_RESTORE_REQUEST": "true"}


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Settings Project", description="the description")


def _client_with_role(project, role_name, *, username=None, **user_flags):
    username = username or f"u-{role_name}".replace(" ", "-")
    user = User.objects.create_user(username=username, password="pw", **user_flags)
    if role_name:
        role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
        ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def pi_client(project):
    return _client_with_role(project, "PI")


def _tab_url(project):
    return reverse("dashboard_tab_project_settings", args=[project.id])


def _content_url(project, section=None):
    url = reverse("dashboard_tab_project_settings_content", args=[project.id])
    return f"{url}?section={section}" if section else url


def _update_url(project):
    return reverse("dashboard_tab_project_settings_general_update", args=[project.id])


def _selected_main_tab(body: str) -> bool:
    return bool(re.search(r'aria-selected="true"[^>]*>.*?Settings', body, re.DOTALL))


def _active_sidebar_link(body: str) -> str | None:
    match = re.search(r'class="etl-sidebar-link active"[^>]*>(?:\s*<[^>]+>)*\s*([A-Za-z&; ]+?)\s*<', body)
    return match.group(1) if match else None


# --- Visibility -----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["PI", "Admin"])
def test_pi_and_admin_see_the_tab_in_the_tablist_and_open_it(project, role):
    client = _client_with_role(project, role)

    assert client.get(_tab_url(project)).status_code == 200
    assert _tab_url(project) in client.get(reverse("dashboard_project", args=[project.id])).content.decode()


@pytest.mark.django_db
def test_staff_and_superuser_who_are_members_see_the_tab(project):
    staff = _client_with_role(project, "Contributor", username="staffer", is_staff=True)
    superuser = _client_with_role(project, "Contributor", username="root", is_superuser=True)

    assert staff.get(_tab_url(project)).status_code == 200
    assert superuser.get(_tab_url(project)).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role", ["Investigator", "Data Manager", "Contributor", "Annotator", "Participant Recruiter", None])
def test_other_members_and_role_less_users_get_404_and_no_tab(project, role):
    ResearchProjectRole.objects.get_or_create(name="PI", defaults={"description": "PI"})
    client = _client_with_role(project, role, username="plain")

    assert client.get(_tab_url(project)).status_code == 404
    assert client.get(_content_url(project, "general")).status_code == 404
    assert client.post(_update_url(project), {"name": "X", "description": "y"}).status_code == 404
    page = client.get(reverse("dashboard_project", args=[project.id]))
    if role:
        assert _tab_url(project) not in page.content.decode()


# --- Full page loads and section switches ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_full_page_defaults_to_general_with_the_settings_tab_selected(pi_client, project):
    body = pi_client.get(_tab_url(project)).content.decode()

    assert _selected_main_tab(body)
    assert _active_sidebar_link(body) == "General"
    assert "project-settings-sidebar" in body


@pytest.mark.django_db
@pytest.mark.parametrize("section", SECTIONS)
def test_every_section_highlights_itself_on_a_full_page_and_an_htmx_swap(pi_client, project, section):
    full = pi_client.get(_content_url(project, section)).content.decode()
    swap = pi_client.get(_content_url(project, section), **HTMX).content.decode()

    assert _active_sidebar_link(full) == SECTION_LABEL[section]
    assert _active_sidebar_link(swap) == SECTION_LABEL[section]
    assert 'id="project-settings-sidebar"' in swap and 'hx-swap-oob="true"' in swap
    assert 'id="dashboard-tablist"' in swap and _selected_main_tab(swap)
    assert "<html" in full and "<html" not in swap


@pytest.mark.django_db
def test_history_restore_gets_a_full_page(pi_client, project):
    assert "<html" in pi_client.get(_content_url(project, "users"), **HISTORY_RESTORE).content.decode()


@pytest.mark.django_db
def test_unknown_section_falls_back_to_general(pi_client, project):
    assert _active_sidebar_link(pi_client.get(_content_url(project, "nope")).content.decode()) == "General"


@pytest.mark.django_db
def test_placeholders_for_users_and_goals_and_goals_links_to_the_goals_tab(pi_client, project):
    users = pi_client.get(_content_url(project, "users")).content.decode()
    goals = pi_client.get(_content_url(project, "goals")).content.decode()

    assert "Placeholder" in users and "Placeholder" in goals
    assert reverse("dashboard_tab_goals", args=[project.id]) in goals


# --- General section ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_general_shows_name_description_and_pis_linked_to_users_and_roles(project):
    pi = User.objects.create_user(username="dr-pi", password="pw")
    role, _ = ResearchProjectRole.objects.get_or_create(name="PI", defaults={"description": "PI"})
    ResearchProjectUserRoleMap.objects.create(user=pi, project=project, role=role)
    client = Client()
    client.force_login(pi)

    body = client.get(_content_url(project, "general")).content.decode()

    assert "Settings Project" in body and "the description" in body
    assert "dr-pi" in body
    assert _content_url(project, "users").replace("&", "&amp;") in body or _content_url(project, "users") in body


@pytest.mark.django_db
def test_editing_name_and_description_persists(pi_client, project):
    response = pi_client.post(_update_url(project), {"name": "Renamed", "description": "new words"}, **HTMX)

    project.refresh_from_db()
    assert response.status_code == 200
    assert (project.name, project.description) == ("Renamed", "new words")


@pytest.mark.django_db
def test_a_name_used_by_another_project_is_rejected_with_an_error(pi_client, project):
    ResearchProject.objects.create(name="Other", description="o")

    response = pi_client.post(_update_url(project), {"name": "Other", "description": "new words"}, **HTMX)

    project.refresh_from_db()
    assert project.name == "Settings Project"
    assert "already" in response.content.decode()


@pytest.mark.django_db
def test_blank_name_is_rejected(pi_client, project):
    pi_client.post(_update_url(project), {"name": "  ", "description": "d"}, **HTMX)

    project.refresh_from_db()
    assert project.name == "Settings Project"


@pytest.mark.parametrize("name", [
    "general_update", "archive", "unarchive", "archive_settings", "data_deletion"])
def test_post_only_settings_views_reject_get(project, pi_client, name):
    url = reverse(f"dashboard_tab_project_settings_{name}", args=[project.id])

    assert pi_client.get(url, **HTMX).status_code == 405


def test_renaming_the_consent_project_is_refused_with_a_message(project, pi_client, settings):
    settings.TASK_CONSENT_RESEARCH_PROJECT_NAME = project.name

    response = pi_client.post(_update_url(project), {"name": "Renamed", "description": "x"}, **HTMX)

    assert response.status_code == 200
    assert "cannot be renamed" in response.content.decode()
    assert ResearchProject.objects.get(pk=project.pk).name == "Settings Project"
