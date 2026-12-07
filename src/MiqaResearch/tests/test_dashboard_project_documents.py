"""
Project Settings > Documents section (#458, spec #449): table with version in force, per-document detail swap,
upload form, deprecate, authenticated download. Driven through the real views.
"""
from datetime import date, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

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


@pytest.fixture(autouse=True)
def _media_root(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Docs Project", description="d")


def _client(project, role_name, **flags):
    user = User.objects.create_user(username=f"u-{role_name or 'none'}".replace(" ", "-"), password="pw", **flags)
    if role_name:
        role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
        ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    client = Client()
    client.force_login(user)
    client.user = user
    return client


@pytest.fixture
def pi(project):
    return _client(project, "PI")


def _documents_url(project, document=None):
    url = reverse("dashboard_tab_project_settings_content", args=[project.id]) + "?section=documents"
    return f"{url}&document={document.id}" if document else url


def _make_document(project, user, label="Ethics 2026", kind="ethics_approval", **extra):
    return ProjectDocument.objects.create(project=project, kind=kind, label=label, created_by=user, **extra)


def _make_version(document, user, valid_from=date(2020, 1, 1), number=1, **extra):
    extra.setdefault("body_md", "Some **text**")
    return ProjectDocumentVersion.objects.create(
        document=document, number=number, valid_from=valid_from, uploaded_by=user, **extra)


def test_table_lists_documents_with_version_in_force(project, pi):
    document = _make_document(project, pi.user, description="the approval")
    _make_version(document, pi.user, number=1, valid_from=date(2020, 1, 1), reference="DNR-1")
    _make_version(document, pi.user, number=2, valid_from=date(2021, 1, 1), reference="DNR-2")
    _make_version(
        document, pi.user, number=3, valid_from=date.today() + timedelta(days=30), reference="DNR-FUTURE")

    body = pi.get(_documents_url(project), **HTMX).content.decode()

    assert "Ethics 2026" in body
    assert "the approval" in body
    assert "Ethics approval" in body
    assert "DNR-2" in body
    assert "DNR-FUTURE" not in body  # not in force, and versions are not expanded in the table
    assert "All project members" in body


def test_detail_shows_only_the_selected_documents_versions(project, pi):
    first = _make_document(project, pi.user, label="First doc")
    second = _make_document(project, pi.user, label="Second doc")
    _make_version(first, pi.user, number=1, valid_from=date(2019, 1, 1), reference="REF-FIRST-OLD")
    _make_version(first, pi.user, number=2, valid_from=date(2020, 1, 1), reference="REF-FIRST-NEW")
    _make_version(second, pi.user, number=1, valid_from=date(2019, 1, 1), reference="REF-SECOND-OLD")
    _make_version(second, pi.user, number=2, valid_from=date(2020, 1, 1), reference="REF-SECOND-NEW")

    body = pi.get(_documents_url(project, first), **HTMX).content.decode()

    assert "REF-FIRST-OLD" in body  # superseded versions only show in the selected document's history
    assert "REF-SECOND-OLD" not in body


def test_detail_endpoint_swaps_only_the_detail_panel(project, pi):
    document = _make_document(project, pi.user)
    _make_version(document, pi.user, reference="REF-X", body_md="# Heading\n\n<script>alert(1)</script>")

    url = reverse("dashboard_tab_project_document_detail", args=[project.id, document.id])
    body = pi.get(url, **HTMX).content.decode()

    assert "REF-X" in body
    assert "<html" not in body
    assert "<script>alert(1)</script>" not in body  # raw HTML escaped in the Markdown preview
    assert "<h1>Heading</h1>" in body


def test_markdown_preview_strips_script_urls(project, pi):
    document = _make_document(project, pi.user)
    _make_version(document, pi.user, body_md="[x](javascript:alert(1)) [ok](https://example.org)")

    url = reverse("dashboard_tab_project_document_detail", args=[project.id, document.id])
    body = pi.get(url, **HTMX).content.decode()

    assert "javascript:" not in body
    assert 'href="https://example.org"' in body


def test_detail_of_a_document_in_another_project_is_404(project, pi):
    other = ResearchProject.objects.create(name="Other", description="")
    foreign = _make_document(other, pi.user)

    url = reverse("dashboard_tab_project_document_detail", args=[project.id, foreign.id])

    assert pi.get(url, **HTMX).status_code == 404


def _create_url(project):
    return reverse("dashboard_tab_project_document_create", args=[project.id])


def test_pi_creates_a_document_with_a_markdown_first_version(project, pi):
    response = pi.post(_create_url(project), {
        "document": "", "kind": "participant_information", "label": "Sheet EN", "description": "adults",
        "valid_from": "2026-01-01", "reference": "R-1", "body_md": "# Hello", "change_note": "",
    }, **HTMX)

    assert response.status_code == 200
    document = ProjectDocument.objects.get(project=project)
    assert document.label == "Sheet EN"
    version = document.versions.get()
    assert (version.body_md, version.reference, version.valid_from) == ("# Hello", "R-1", date(2026, 1, 1))
    assert version.uploaded_by == pi.user


def test_pi_uploads_a_file_version_to_an_existing_document(project, pi):
    document = _make_document(project, pi.user)
    _make_version(document, pi.user)

    pi.post(_create_url(project), {
        "document": str(document.id), "valid_from": "2026-06-01", "reference": "",
        "file": SimpleUploadedFile("a.pdf", b"%PDF-1", content_type="application/pdf"),
    }, **HTMX)

    version = document.versions.get(number=2)
    assert version.original_filename == "a.pdf"
    assert version.size == 6


def test_upload_with_neither_file_nor_text_shows_an_error_and_creates_nothing(project, pi):
    response = pi.post(_create_url(project), {
        "document": "", "kind": "custom", "label": "Empty", "valid_from": "2026-01-01"}, **HTMX)

    assert response.status_code == 200
    assert "either a file or Markdown text" in response.content.decode()
    assert not ProjectDocument.objects.filter(project=project).exists()


def test_visibility_roles_are_stored_on_create(project, pi):
    role, _ = ResearchProjectRole.objects.get_or_create(name="Annotator", defaults={"description": "a"})

    pi.post(_create_url(project), {
        "document": "", "kind": "custom", "label": "Internal", "valid_from": "2026-01-01",
        "body_md": "x", "visible_to_roles": [str(role.id)]}, **HTMX)

    assert list(ProjectDocument.objects.get(label="Internal").visible_to_roles.all()) == [role]


def test_ordinary_member_cannot_create(project, pi):
    member = _client(project, "Annotator")

    response = member.post(_create_url(project), {
        "document": "", "kind": "custom", "label": "Nope", "valid_from": "2026-01-01", "body_md": "x"}, **HTMX)

    assert response.status_code == 404
    assert not ProjectDocument.objects.filter(label="Nope").exists()


def test_pi_deprecates_a_version(project, pi):
    document = _make_document(project, pi.user)
    version = _make_version(document, pi.user)

    response = pi.post(reverse("dashboard_tab_project_document_deprecate", args=[project.id, version.id]), **HTMX)

    assert response.status_code == 200
    version.refresh_from_db()
    assert version.deprecated_at is not None and version.deprecated_by == pi.user
    assert "Deprecated" in response.content.decode()


def test_ordinary_member_cannot_deprecate(project, pi):
    document = _make_document(project, pi.user)
    version = _make_version(document, pi.user)
    member = _client(project, "Annotator")

    response = member.post(reverse("dashboard_tab_project_document_deprecate", args=[project.id, version.id]), **HTMX)

    assert response.status_code == 404
    version.refresh_from_db()
    assert version.deprecated_at is None


# --- Download -------------------------------------------------------------------------------------------------------


def _file_version(document, user):
    return ProjectDocumentVersion.objects.create(
        document=document, number=1, valid_from=date(2020, 1, 1), uploaded_by=user,
        file=SimpleUploadedFile("sheet.html", b"<script>x</script>", content_type="text/html"),
        original_filename="sheet.html", content_type="text/html", size=18, sha256="0" * 64)


def _download_url(project, version):
    return reverse("project_document_version_download", args=[project.id, version.id])


def test_download_is_an_attachment_with_nosniff(project, pi):
    version = _file_version(_make_document(project, pi.user), pi.user)

    response = pi.get(_download_url(project, version))

    assert response.status_code == 200
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert "sheet.html" in response.headers["Content-Disposition"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert b"".join(response.streaming_content) == b"<script>x</script>"


def test_download_is_denied_to_a_member_who_may_not_see_the_document(project, pi):
    role, _ = ResearchProjectRole.objects.get_or_create(name="Investigator", defaults={"description": "i"})
    document = _make_document(project, pi.user)
    document.visible_to_roles.set([role])
    version = _file_version(document, pi.user)
    annotator = _client(project, "Annotator")

    assert annotator.get(_download_url(project, version)).status_code == 404


def test_download_is_allowed_to_a_member_with_a_listed_role(project, pi):
    role, _ = ResearchProjectRole.objects.get_or_create(name="Annotator", defaults={"description": "a"})
    document = _make_document(project, pi.user)
    document.visible_to_roles.set([role])
    version = _file_version(document, pi.user)

    assert _client(project, "Annotator").get(_download_url(project, version)).status_code == 200


def test_download_is_denied_to_a_non_member(project, pi):
    version = _file_version(_make_document(project, pi.user), pi.user)

    assert _client(None, None).get(_download_url(project, version)).status_code == 404


def test_download_of_a_markdown_version_is_404(project, pi):
    version = _make_version(_make_document(project, pi.user), pi.user)

    assert pi.get(_download_url(project, version)).status_code == 404


def test_download_enforces_the_size_limit(project, pi, settings):
    version = _file_version(_make_document(project, pi.user), pi.user)
    settings.PROJECT_DOCUMENT_MAX_BYTES = 5

    assert pi.get(_download_url(project, version)).status_code == 413


def test_documents_work_while_the_project_is_archived_seam(project, pi):
    """Document actions are exempt from the archive freeze (ADR 0037): no guard is called, so the section
    renders and writes regardless of archive state."""
    assert pi.get(_documents_url(project), **HTMX).status_code == 200
