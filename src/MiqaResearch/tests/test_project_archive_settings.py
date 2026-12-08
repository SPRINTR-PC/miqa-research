"""Archive & retention section of Project Settings (#451): permissions per role, form validation, the views, escaped
Markdown, archived-state UI and the project list's Archived filter. Driven through the real views."""
import datetime

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from MiqaResearch.data.models import (
    AuditLog,
    ProjectArchive,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)
from MiqaResearch.interfaces.http.forms.project_settings import ProjectArchiveForm
from MiqaResearch.readers.project_archive import get_custodian_candidates
from MiqaResearch.readers.project_settings_permissions import project_settings_permissions_for_roles

User = get_user_model()
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Arch Project", description="d")


def _user(project, role_name, username, **flags):
    user = User.objects.create_user(username=username, password="pw", **flags)
    if role_name:
        role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
        ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    return user


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _form(project, data=None):
    return ProjectArchiveForm(data, custodians=async_to_sync(get_custodian_candidates)(project))


def _archive_url(project):
    return reverse("dashboard_tab_project_settings_archive", args=[project.id])


def _unarchive_url(project):
    return reverse("dashboard_tab_project_settings_unarchive", args=[project.id])


def _section_url(project):
    return reverse("dashboard_tab_project_settings_content", args=[project.id]) + "?section=archive"


def _post_data(custodian, **extra):
    return {"reason_md": "Study finished", "custodian": str(custodian.pk), "monitor_inclusion": "on"} | extra


def test_archive_permission_matrix():
    def can(**kwargs):
        return project_settings_permissions_for_roles(**kwargs).can_archive

    assert can(role_names={"PI"}) and can(role_names={"Admin"})
    assert can(role_names=set(), is_staff=True) and can(role_names=set(), is_superuser=True)
    assert not can(role_names={"Investigator"}) and not can(role_names={"Data Manager"})


@pytest.mark.parametrize("role,flags", [("PI", {}), ("Admin", {}), ("Investigator", {"is_staff": True}),
                                         ("Investigator", {"is_superuser": True})])
def test_each_allowed_role_can_archive_and_unarchive(project, role, flags):
    user = _user(project, role, "actor", **flags)
    client = _client(user)

    response = client.post(_archive_url(project), _post_data(user), **HTMX)

    assert response.status_code == 200
    assert ProjectArchive.objects.filter(project=project, unarchived_at__isnull=True).exists()
    assert AuditLog.objects.filter(event_type="project_archived", project=project).exists()

    response = client.post(_unarchive_url(project), {"reason_md": "mistake"}, **HTMX)

    assert response.status_code == 200
    assert not ProjectArchive.objects.filter(project=project, unarchived_at__isnull=True).exists()
    assert AuditLog.objects.filter(event_type="project_unarchived", project=project).exists()


def test_a_plain_member_cannot_archive(project):
    pi = _user(project, "PI", "pi")
    member = _user(project, "Investigator", "member")

    response = _client(member).post(_archive_url(project), _post_data(pi), **HTMX)

    assert response.status_code == 404
    assert not ProjectArchive.objects.exists()


def test_a_plain_member_cannot_unarchive(project):
    pi = _user(project, "PI", "pi")
    member = _user(project, "Investigator", "member")
    ProjectArchive.objects.create(project=project, archived_by=pi, reason_md="r", custodian=pi)

    response = _client(member).post(_unarchive_url(project), {"reason_md": "x"}, **HTMX)

    assert response.status_code == 404
    assert ProjectArchive.objects.filter(unarchived_at__isnull=True).exists()


def test_archiving_an_archived_project_shows_an_error(project):
    pi = _user(project, "PI", "pi")
    client = _client(pi)
    client.post(_archive_url(project), _post_data(pi), **HTMX)

    response = client.post(_archive_url(project), _post_data(pi), **HTMX)

    assert "already archived" in response.content.decode()
    assert ProjectArchive.objects.count() == 1


def test_the_consent_project_cannot_be_archived_via_the_view(project, settings):
    settings.TASK_CONSENT_RESEARCH_PROJECT_NAME = project.name
    pi = _user(project, "PI", "pi")

    response = _client(pi).post(_archive_url(project), _post_data(pi), **HTMX)

    assert "Consent Project" in response.content.decode()
    assert not ProjectArchive.objects.exists()


def test_form_requires_a_non_blank_reason(project):
    pi = _user(project, "PI", "pi")

    assert not _form(project, {"reason_md": "   ", "custodian": str(pi.pk)}).is_valid()
    assert not _form(project, {"reason_md": "x" * 5001, "custodian": str(pi.pk)}).is_valid()
    assert _form(project, {"reason_md": "x" * 5000, "custodian": str(pi.pk)}).is_valid()


def test_form_custodian_is_required_and_must_be_an_active_user_with_a_role(project):
    pi = _user(project, "PI", "pi")
    outsider = User.objects.create_user(username="outsider", password="pw")
    inactive = _user(project, "Investigator", "gone", is_active=False)

    assert not _form(project, {"reason_md": "r"}).is_valid()
    assert not _form(project, {"reason_md": "r", "custodian": str(outsider.pk)}).is_valid()
    assert not _form(project, {"reason_md": "r", "custodian": str(inactive.pk)}).is_valid()
    assert _form(project, {"reason_md": "r", "custodian": str(pi.pk)}).is_valid()


def test_form_deletion_eligible_date_is_today_or_later_and_optional(project):
    pi = _user(project, "PI", "pi")
    base = {"reason_md": "r", "custodian": str(pi.pk)}
    today = timezone.localdate()

    assert _form(project, base).is_valid()
    assert _form(project, base | {"deletion_eligible_date": today.isoformat()}).is_valid()
    past = (today - datetime.timedelta(days=1)).isoformat()
    assert not _form(project, base | {"deletion_eligible_date": past}).is_valid()


def test_form_monitor_flag_defaults_to_included(project):
    pi = _user(project, "PI", "pi")
    form = _form(project)

    assert form.fields["monitor_inclusion"].initial is True
    assert [value for value, _label in form.fields["custodian"].choices] == [str(pi.pk)]


def test_the_archive_flag_and_date_are_stored(project):
    pi = _user(project, "PI", "pi")
    other = _user(project, "Investigator", "inv")
    date = (timezone.localdate() + datetime.timedelta(days=30)).isoformat()

    _client(pi).post(
        _archive_url(project), {"reason_md": "r", "custodian": str(other.pk), "deletion_eligible_date": date}, **HTMX)

    row = ProjectArchive.objects.get()
    assert (row.custodian_id, row.deletion_eligible_date.isoformat()) == (other.pk, date)
    project.refresh_from_db()
    assert project.monitor_inclusion is False  # checkbox left unticked


def test_reason_renders_as_markdown_with_raw_html_escaped(project):
    pi = _user(project, "PI", "pi")
    ProjectArchive.objects.create(
        project=project, archived_by=pi, custodian=pi, reason_md="**bold** <script>alert(1)</script>")

    body = _client(pi).get(_section_url(project), **HTMX).content.decode()

    assert "<strong>bold</strong>" in body
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;" in body


def test_archived_state_shows_chip_banner_and_history_of_earlier_cycles(project):
    pi = _user(project, "PI", "pi")
    ProjectArchive.objects.create(
        project=project, archived_by=pi, custodian=pi, reason_md="first cycle",
        unarchived_at=timezone.now(), unarchived_by=pi, unarchive_reason_md="mistaken")
    ProjectArchive.objects.create(project=project, archived_by=pi, custodian=pi, reason_md="second cycle")

    full = _client(pi).get(
        reverse("dashboard_tab_project_settings", args=[project.id]) + "?section=archive").content.decode()
    section = _client(pi).get(_section_url(project), **HTMX).content.decode()

    assert 'id="project-status-chip"' in full and 'id="project-banner"' in full
    assert "Archive &amp; retention" in full
    assert "second cycle" in section and "first cycle" in section and "mistaken" in section


def test_active_project_has_no_archived_chip(project):
    pi = _user(project, "PI", "pi")

    full = _client(pi).get(reverse("dashboard_tab_project_settings", args=[project.id])).content.decode()

    assert 'id="project-status-chip"' not in full


def test_archived_projects_are_hidden_from_the_default_list_and_shown_under_the_filter(db):
    active = ResearchProject.objects.create(name="Live One", description="d")
    archived = ResearchProject.objects.create(name="Old One", description="d")
    pi = _user(active, "PI", "pi")
    _user(archived, None, "dummy")
    role = ResearchProjectRole.objects.get(name="PI")
    ResearchProjectUserRoleMap.objects.create(user=pi, project=archived, role=role)
    ProjectArchive.objects.create(project=archived, archived_by=pi, custodian=pi, reason_md="r")
    client = _client(pi)

    default = client.get(reverse("dashboard")).content.decode()
    filtered = client.get(reverse("dashboard") + "?archived=1").content.decode()

    assert "Live One" in default and "Old One" not in default
    assert "Old One" in filtered and "Live One" not in filtered
