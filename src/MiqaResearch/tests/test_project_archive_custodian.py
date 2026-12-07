"""Archived-project management and the Custodian's view (#455, spec #449): who edits Custodian / Deletion Eligible Date
/ monitor flag, Custodian-only tab visibility, the deactivated-Custodian warning and the audit before/after."""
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
    ProjectDocument,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)
from MiqaResearch.readers.project_archive import is_archive_custodian
from MiqaResearch.readers.project_documents import can_view_project_document
from MiqaResearch.readers.project_settings_permissions import project_settings_permissions_for_roles

User = get_user_model()
HTMX = {"HTTP_HX_REQUEST": "true"}
SETTINGS_URL = "dashboard_tab_project_settings"
EDIT_URL = "dashboard_tab_project_settings_archive_settings"


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Custodian Project", description="d")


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


def _url(name, project):
    return reverse(name, args=[project.id])


def _section(project, section):
    return _url("dashboard_tab_project_settings_content", project) + f"?section={section}"


@pytest.fixture
def archived(project):
    pi = _user(project, "PI", "pi")
    custodian = _user(project, "Investigator", "custodian")
    return ProjectArchive.objects.create(
        project=project, archived_by=pi, reason_md="done", custodian=custodian,
        deletion_eligible_date=datetime.date(2099, 1, 1))


def _edit_data(user, **extra):
    return {"custodian": str(user.pk), "deletion_eligible_date": "2099-06-01"} | extra


# --- reader -------------------------------------------------------------------------------------------------

def test_is_archive_custodian_only_for_the_open_archive_row(project, archived):
    other = _user(project, "Investigator", "other")

    assert async_to_sync(is_archive_custodian)(archived.custodian, project.id)
    assert not async_to_sync(is_archive_custodian)(other, project.id)
    ProjectArchive.objects.filter(pk=archived.pk).update(unarchived_at=timezone.now())
    assert not async_to_sync(is_archive_custodian)(archived.custodian, project.id)


def test_custodian_sees_every_project_document(project, archived):
    document = ProjectDocument.objects.create(
        project=project, kind="custom", label="Internal", created_by=archived.archived_by)
    document.visible_to_roles.add(ResearchProjectRole.objects.get(name="PI"))

    assert async_to_sync(can_view_project_document)(archived.custodian, document)
    ProjectArchive.objects.filter(pk=archived.pk).update(unarchived_at=timezone.now())
    assert not async_to_sync(can_view_project_document)(archived.custodian, document)


# --- permissions --------------------------------------------------------------------------------------------

def test_edit_archive_settings_permission_matrix():
    def perms(**kwargs):
        return project_settings_permissions_for_roles(**kwargs)

    for allowed in (perms(role_names={"PI"}), perms(role_names={"Admin"}), perms(role_names=set(), is_staff=True),
                    perms(role_names=set(), is_superuser=True)):
        assert allowed.can_edit_archive_settings
    custodian = perms(role_names={"Investigator"}, is_custodian=True)
    assert not custodian.can_edit_archive_settings and not perms(role_names={"Investigator"}).can_edit_archive_settings
    assert custodian.can_view and not custodian.can_edit_general and not custodian.can_archive
    assert not perms(role_names={"Investigator"}).can_view


@pytest.mark.parametrize("role,flags", [("PI", {}), ("Admin", {}), ("Investigator", {"is_staff": True}),
                                         ("Investigator", {"is_superuser": True})])
def test_allowed_roles_edit_archive_settings_with_audit_before_after(project, archived, role, flags):
    actor = _user(project, role, "actor", **flags)

    response = _client(actor).post(_url(EDIT_URL, project), _edit_data(actor), **HTMX)

    assert response.status_code == 200
    row = ProjectArchive.objects.get(pk=archived.pk)
    assert row.custodian == actor and row.deletion_eligible_date == datetime.date(2099, 6, 1)
    project.refresh_from_db()
    assert project.monitor_inclusion is False  # checkbox absent from the POST
    event = AuditLog.objects.get(event_type="archive_settings_changed", project=project)
    assert event.user == actor
    assert event.metadata["before"] == {
        "custodian": archived.custodian.pk, "deletion_eligible_date": "2099-01-01", "monitor_inclusion": True}
    assert event.metadata["after"] == {
        "custodian": actor.pk, "deletion_eligible_date": "2099-06-01", "monitor_inclusion": False}


def test_the_custodian_cannot_edit_archive_settings(project, archived):
    response = _client(archived.custodian).post(_url(EDIT_URL, project), _edit_data(archived.custodian), **HTMX)

    assert response.status_code == 404
    assert ProjectArchive.objects.get(pk=archived.pk).deletion_eligible_date == datetime.date(2099, 1, 1)
    assert not AuditLog.objects.filter(event_type="archive_settings_changed").exists()


def test_a_plain_member_cannot_edit_archive_settings(project, archived):
    member = _user(project, "Investigator", "member")

    response = _client(member).post(_url(EDIT_URL, project), _edit_data(member), **HTMX)

    assert response.status_code == 404
    assert not AuditLog.objects.filter(event_type="archive_settings_changed").exists()


def test_edit_validation_and_unarchived_project(project, archived):
    pi = archived.archived_by
    client = _client(pi)
    url = _url(EDIT_URL, project)
    past = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()

    client.post(url, _edit_data(pi, deletion_eligible_date=past), **HTMX)
    assert ProjectArchive.objects.get(pk=archived.pk).deletion_eligible_date == datetime.date(2099, 1, 1)

    inactive = _user(project, "Investigator", "gone", is_active=False)
    client.post(url, _edit_data(inactive), **HTMX)
    assert ProjectArchive.objects.get(pk=archived.pk).custodian == archived.custodian

    ProjectArchive.objects.filter(pk=archived.pk).update(unarchived_at=timezone.now())
    client.post(url, _edit_data(pi), **HTMX)
    assert not AuditLog.objects.filter(event_type="archive_settings_changed").exists()


def test_an_unchanged_past_date_may_be_kept_and_no_change_writes_no_audit(project):
    pi = _user(project, "PI", "pi")
    past = datetime.date(2020, 1, 1)
    row = ProjectArchive.objects.create(
        project=project, archived_by=pi, reason_md="r", custodian=pi, deletion_eligible_date=past)

    _client(pi).post(
        _url(EDIT_URL, project),
        {"custodian": str(pi.pk), "deletion_eligible_date": "2020-01-01", "monitor_inclusion": "on"}, **HTMX)

    assert ProjectArchive.objects.get(pk=row.pk).deletion_eligible_date == past
    assert not AuditLog.objects.filter(event_type="archive_settings_changed").exists()


# --- custodian-only tab -------------------------------------------------------------------------------------

def test_custodian_sees_the_settings_tab_with_only_the_archive_section(project, archived):
    client = _client(archived.custodian)

    tab = client.get(_url("dashboard_project", project))
    page = client.get(_url(SETTINGS_URL, project), **HTMX)

    assert _url(SETTINGS_URL, project) in tab.content.decode()
    assert page.status_code == 200
    html = page.content.decode()
    assert "section=archive" in html and "Archive record" in html
    for other in ("general", "documents", "consent", "users", "goals"):
        assert f"section={other}" not in html


def test_archive_history_is_hidden_from_the_custodian_but_shown_to_managers(project, archived):
    ProjectArchive.objects.create(
        project=project, archived_by=archived.archived_by, reason_md="earlier-cycle-reason", custodian=archived.custodian,
        archived_at=timezone.now() - datetime.timedelta(days=9), unarchived_at=timezone.now() - datetime.timedelta(days=5),
        unarchived_by=archived.archived_by, unarchive_reason_md="x")

    custodian_html = _client(archived.custodian).get(_url(SETTINGS_URL, project), **HTMX).content.decode()
    pi_html = _client(archived.archived_by).get(_section(project, "archive"), **HTMX).content.decode()

    assert "earlier-cycle-reason" not in custodian_html and "archive-history" not in custodian_html
    assert "earlier-cycle-reason" in pi_html


@pytest.mark.parametrize("section", ["general", "documents", "consent", "users", "goals", "bogus"])
def test_custodian_cannot_reach_other_sections(project, archived, section):
    assert _client(archived.custodian).get(_section(project, section), **HTMX).status_code == 404


def test_custodian_cannot_post_general_archive_or_unarchive(project, archived):
    client = _client(archived.custodian)

    general = client.post(
        _url("dashboard_tab_project_settings_general_update", project), {"name": "X", "description": "y"}, **HTMX)
    archive = client.post(
        _url("dashboard_tab_project_settings_archive", project),
        {"reason_md": "x", "custodian": str(archived.custodian.pk)}, **HTMX)
    unarchive = client.post(_url("dashboard_tab_project_settings_unarchive", project), {"reason_md": "x"}, **HTMX)

    assert (general.status_code, archive.status_code, unarchive.status_code) == (404, 404, 404)
    project.refresh_from_db()
    assert project.name == "Custodian Project"
    assert ProjectArchive.objects.filter(pk=archived.pk, unarchived_at__isnull=True).exists()


def test_custodian_of_an_unarchived_project_has_no_tab(project, archived):
    ProjectArchive.objects.filter(pk=archived.pk).update(unarchived_at=timezone.now())

    assert _client(archived.custodian).get(_url(SETTINGS_URL, project), **HTMX).status_code == 404


def test_managers_see_every_section_and_the_edit_form(project, archived):
    client = _client(archived.archived_by)

    html = client.get(_url(SETTINGS_URL, project), **HTMX).content.decode()
    archive_html = client.get(_section(project, "archive"), **HTMX).content.decode()

    assert "section=general" in html
    assert 'name="deletion_eligible_date"' in archive_html


def test_custodian_does_not_get_the_edit_or_unarchive_forms(project, archived):
    html = _client(archived.custodian).get(_section(project, "archive"), **HTMX).content.decode()

    assert 'name="deletion_eligible_date"' not in html and "Unarchive" not in html


# --- warning ------------------------------------------------------------------------------------------------

def test_deactivated_custodian_warns_staff_and_superusers_only(project, archived):
    staff = _user(project, "Investigator", "staff", is_staff=True)
    superuser = _user(project, "Investigator", "super", is_superuser=True)
    pi = archived.archived_by
    marker = "Archive Custodian is deactivated"

    for user in (staff, superuser, pi):
        assert marker not in _client(user).get(_section(project, "archive"), **HTMX).content.decode()

    User.objects.filter(pk=archived.custodian.pk).update(is_active=False)

    assert marker in _client(staff).get(_section(project, "archive"), **HTMX).content.decode()
    assert marker in _client(superuser).get(_section(project, "archive"), **HTMX).content.decode()
    assert marker not in _client(pi).get(_section(project, "archive"), **HTMX).content.decode()


def test_managers_reach_the_documents_section_custodian_does_not_reach_document_views(project, archived):
    document = ProjectDocument.objects.create(
        project=project, kind="custom", label="Doc", created_by=archived.archived_by)

    assert _client(archived.archived_by).get(_section(project, "documents"), **HTMX).status_code == 200
    detail = reverse("dashboard_tab_project_document_detail", args=[project.id, document.id])
    assert _client(archived.archived_by).get(detail, **HTMX).status_code == 200
    assert _client(archived.custodian).get(detail, **HTMX).status_code == 404
