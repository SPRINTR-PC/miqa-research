"""
Read-only Documents dashboard tab (#459, spec #449): shown only to viewers who may see at least one document,
role-restricted documents hidden, Markdown escaped, files via the download view, works on archived projects.
"""
from datetime import date

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from MiqaResearch.actions.project_archive import archive_project
from MiqaResearch.data.models import (
    ProjectDocument,
    ProjectDocumentVersion,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)

User = get_user_model()
HTMX = {"HTTP_HX_REQUEST": "true"}
pytestmark = pytest.mark.django_db


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Docs Tab Project", description="d")


def _client(project, role_name, **flags):
    user = User.objects.create_user(username=f"u-{role_name}".replace(" ", "-"), password="pw", **flags)
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    client = Client()
    client.force_login(user)
    client.user = user
    return client


def _doc(project, user, label="Ethics 2026", roles=(), body="Some **text**"):
    document = ProjectDocument.objects.create(project=project, kind="ethics_approval", label=label, created_by=user)
    for name in roles:
        role, _ = ResearchProjectRole.objects.get_or_create(name=name, defaults={"description": name})
        document.visible_to_roles.add(role)
    ProjectDocumentVersion.objects.create(
        document=document, number=1, valid_from=date(2020, 1, 1), uploaded_by=user, body_md=body)
    return document


def _url(project, document=None):
    url = reverse("dashboard_tab_documents", args=[project.id])
    return f"{url}?document={document.id}" if document else url


def _project_page(project):
    return reverse("dashboard_project", args=[project.id])


def test_member_sees_tab_and_read_only_table(project):
    owner = _client(project, "PI")
    member = _client(project, "Researcher")
    _doc(project, owner.user)

    page = member.get(_project_page(project)).content.decode()
    assert reverse("dashboard_tab_documents", args=[project.id]) in page

    body = member.get(_url(project), **HTMX).content.decode()
    assert "Ethics 2026" in body
    assert "Upload" not in body and "Deprecate" not in body


def test_member_with_nothing_visible_gets_no_tab_and_404(project):
    owner = _client(project, "PI")
    member = _client(project, "Researcher")
    _doc(project, owner.user, roles=["PI"])

    page = member.get(_project_page(project)).content.decode()
    assert reverse("dashboard_tab_documents", args=[project.id]) not in page
    assert member.get(_url(project), **HTMX).status_code == 404


def test_role_restricted_document_hidden_from_other_roles(project):
    owner = _client(project, "PI")
    member = _client(project, "Researcher")
    _doc(project, owner.user, label="Public doc")
    hidden = _doc(project, owner.user, label="Internal doc", roles=["PI"])

    body = member.get(_url(project), **HTMX).content.decode()
    assert "Public doc" in body and "Internal doc" not in body
    assert "Internal doc" not in member.get(_url(project, hidden), **HTMX).content.decode()


def test_markdown_rendered_with_raw_html_escaped(project):
    owner = _client(project, "PI")
    member = _client(project, "Researcher")
    document = _doc(project, owner.user, body="**bold** <script>alert(1)</script>")

    body = member.get(_url(project, document), **HTMX).content.decode()
    assert "<strong>bold</strong>" in body
    assert "<script>alert(1)</script>" not in body


def test_tab_works_while_project_archived(project):
    owner = _client(project, "PI")
    member = _client(project, "Researcher")
    _doc(project, owner.user)
    async_to_sync(archive_project)(
        project=project, archived_by=owner.user, reason_md="done", custodian=owner.user,
        deletion_eligible_date=None, monitor_inclusion=True)

    assert reverse("dashboard_tab_documents", args=[project.id]) in member.get(_project_page(project)).content.decode()
    response = member.get(_url(project), **HTMX)
    assert response.status_code == 200 and "Ethics 2026" in response.content.decode()
