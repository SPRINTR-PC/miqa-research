"""Project Document actions (#457): create, add immutable version, deprecate (irreversible), edit metadata,
change visibility. Who may act, audit events, size limit, and the archive-freeze exemption seam."""
from datetime import date

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from contract.constants.audit_log import (
    DATA_ACCESS_EVENT_TYPES,
    EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED,
    EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED,
    EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED,
)
from contract.constants.research_project_role import (
    PROJECT_ROLE_ADMIN,
    PROJECT_ROLE_ANNOTATOR,
    PROJECT_ROLE_INVESTIGATOR,
    PROJECT_ROLE_PI,
)
from MiqaResearch.actions.project_documents import (
    ProjectDocumentConflict,
    ProjectDocumentContentInvalid,
    ProjectDocumentFileTooLarge,
    ProjectDocumentPermissionDenied,
    ProjectDocumentVersionAlreadyDeprecated,
    add_document_version,
    create_project_document,
    deprecate_document_version,
    set_document_visibility,
    update_document_details,
    update_version_change_note,
)
from MiqaResearch.data.models import (
    AuditLog,
    ProjectDocument,
    ProjectDocumentVersion,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)

User = get_user_model()
run = async_to_sync
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _media_root(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Action project", description="")


def _member(project, role_name):
    user = User.objects.create_user(username=f"u-{role_name.lower().replace(' ', '')}", password="pw")
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    return user


@pytest.fixture
def pi(project):
    return _member(project, PROJECT_ROLE_PI)


@pytest.fixture
def document(project, pi):
    return run(create_project_document)(
        project=project, user=pi, request=None, kind="ethics_approval", label="Ethics", description="d")


def _add(document, user, valid_from=date(2026, 1, 1), **extra):
    extra.setdefault("body_md", "text")
    return run(add_document_version)(document=document, user=user, request=None, valid_from=valid_from, **extra)


# --- create ---------------------------------------------------------------------------------------

def test_create_document(document, pi, project):
    assert (document.project, document.kind, document.label, document.created_by) == (
        project, "ethics_approval", "Ethics", pi)
    assert not document.visible_to_roles.exists()


@pytest.mark.parametrize("role_name", [PROJECT_ROLE_PI, PROJECT_ROLE_ADMIN])
def test_pi_and_admin_may_create_documents(project, role_name):
    user = _member(project, role_name)

    document = run(create_project_document)(
        project=project, user=user, request=None, kind="custom", label="X")

    assert document.pk


def test_staff_and_superusers_may_create_documents_without_a_role(project):
    staff = User.objects.create_user(username="staff", password="pw", is_staff=True)
    root = User.objects.create_superuser(username="root", password="pw", email="r@example.org")

    for user in (staff, root):
        run(create_project_document)(project=project, user=user, request=None, kind="custom", label="X")


def test_an_ordinary_member_may_not_create_documents(project):
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)

    with pytest.raises(ProjectDocumentPermissionDenied):
        run(create_project_document)(project=project, user=annotator, request=None, kind="custom", label="X")
    assert not ProjectDocument.objects.exists()


def test_create_document_may_restrict_visibility_up_front(project, pi):
    role, _ = ResearchProjectRole.objects.get_or_create(name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})

    document = run(create_project_document)(
        project=project, user=pi, request=None, kind="custom", label="X", visible_to_roles=[role])

    assert list(document.visible_to_roles.all()) == [role]


# --- add version ----------------------------------------------------------------------------------

def test_versions_are_numbered_automatically_in_upload_order(document, pi):
    first = _add(document, pi, valid_from=date(2026, 5, 1))
    backdated = _add(document, pi, valid_from=date(2026, 2, 1))

    assert (first.number, backdated.number) == (1, 2)


def test_a_markdown_version_is_recorded_with_reference_and_uploader(document, pi):
    version = _add(document, pi, body_md="# Hello", reference="Dnr 2026/123", change_note="initial")

    assert (version.body_md, version.reference, version.uploaded_by, version.change_note) == (
        "# Hello", "Dnr 2026/123", pi, "initial")
    assert not version.file


def test_a_file_version_records_filename_type_size_and_sha256(document, pi):
    upload = SimpleUploadedFile("approval.pdf", b"hello", content_type="application/pdf")

    version = _add(document, pi, file=upload, body_md="")

    assert (version.original_filename, version.content_type, version.size) == ("approval.pdf", "application/pdf", 5)
    assert version.sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert version.file.name.startswith(f"PROJECT_DOCUMENTS/{document.project_id}/{document.id}/1/")
    assert version.file.read() == b"hello"


def test_any_file_type_is_accepted(document, pi):
    version = _add(document, pi, file=SimpleUploadedFile("x.exe", b"MZ"), body_md="")

    assert version.original_filename == "x.exe"


@pytest.mark.parametrize("extra", [{"body_md": ""}, {"body_md": "   "}])
def test_a_version_needs_a_file_or_text(document, pi, extra):
    with pytest.raises(ProjectDocumentContentInvalid):
        _add(document, pi, **extra)


def test_a_version_cannot_have_both_file_and_text(document, pi):
    with pytest.raises(ProjectDocumentContentInvalid):
        _add(document, pi, file=SimpleUploadedFile("x.txt", b"x"), body_md="text")


def test_a_file_over_the_configured_limit_is_rejected(document, pi, settings):
    settings.PROJECT_DOCUMENT_MAX_BYTES = 4

    with pytest.raises(ProjectDocumentFileTooLarge):
        _add(document, pi, file=SimpleUploadedFile("x.bin", b"12345"), body_md="")
    assert not ProjectDocumentVersion.objects.exists()


def test_a_file_at_the_limit_is_accepted(document, pi, settings):
    settings.PROJECT_DOCUMENT_MAX_BYTES = 4

    assert _add(document, pi, file=SimpleUploadedFile("x.bin", b"1234"), body_md="").size == 4


def test_the_default_size_limit_is_50_mb(settings):
    assert settings.PROJECT_DOCUMENT_MAX_BYTES == 50 * 1024 * 1024


def test_a_second_version_with_the_same_valid_from_is_a_conflict(document, pi):
    _add(document, pi)

    with pytest.raises(ProjectDocumentConflict):
        _add(document, pi)
    assert document.versions.count() == 1


def test_adding_a_version_is_audited_without_content(document, pi, project):
    version = _add(document, pi, body_md="secret text", reference="Dnr 1")

    [event] = AuditLog.objects.filter(event_type=EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED)
    assert (event.user, event.project) == (pi, project)
    assert event.metadata == {"project_document_id": str(document.id), "project_document_version_id": str(version.id)}


def test_all_document_audit_events_use_the_ten_year_class():
    assert {
        EVENT_TYPE_PROJECT_DOCUMENT_VERSION_UPLOADED,
        EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED,
        EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED,
    } <= DATA_ACCESS_EVENT_TYPES


def test_an_ordinary_member_may_not_add_a_version(document, project):
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)

    with pytest.raises(ProjectDocumentPermissionDenied):
        _add(document, annotator)


# --- deprecate ------------------------------------------------------------------------------------

def test_deprecating_stamps_time_and_user_and_audits(document, pi, project):
    version = _add(document, pi)

    run(deprecate_document_version)(version=version, user=pi, request=None)

    version.refresh_from_db()
    assert version.deprecated_at is not None
    assert version.deprecated_by == pi
    assert AuditLog.objects.filter(
        event_type=EVENT_TYPE_PROJECT_DOCUMENT_VERSION_DEPRECATED, project=project,
        metadata={"project_document_id": str(document.id), "project_document_version_id": str(version.id)}).count() == 1


def test_deprecation_is_irreversible_and_not_repeatable(document, pi):
    version = _add(document, pi)
    run(deprecate_document_version)(version=version, user=pi, request=None)
    stamped = ProjectDocumentVersion.objects.get(pk=version.pk).deprecated_at

    with pytest.raises(ProjectDocumentVersionAlreadyDeprecated):
        run(deprecate_document_version)(version=version, user=pi, request=None)
    assert ProjectDocumentVersion.objects.get(pk=version.pk).deprecated_at == stamped


def test_an_ordinary_member_may_not_deprecate(document, pi, project):
    version = _add(document, pi)
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)

    with pytest.raises(ProjectDocumentPermissionDenied):
        run(deprecate_document_version)(version=version, user=annotator, request=None)


# --- edit label / description / note --------------------------------------------------------------

def test_label_and_description_are_editable(document, pi):
    run(update_document_details)(document=document, user=pi, request=None, label="New", description="New d")

    document.refresh_from_db()
    assert (document.label, document.description) == ("New", "New d")


def test_change_note_is_editable_but_content_is_not(document, pi):
    version = _add(document, pi, body_md="original")

    run(update_version_change_note)(version=version, user=pi, request=None, change_note="clarified")

    version.refresh_from_db()
    assert (version.change_note, version.body_md) == ("clarified", "original")


def test_an_ordinary_member_may_not_edit(document, project, pi):
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)
    version = _add(document, pi)

    with pytest.raises(ProjectDocumentPermissionDenied):
        run(update_document_details)(document=document, user=annotator, request=None, label="x", description="")
    with pytest.raises(ProjectDocumentPermissionDenied):
        run(update_version_change_note)(version=version, user=annotator, request=None, change_note="x")


# --- visibility -----------------------------------------------------------------------------------

def test_changing_visibility_replaces_the_role_set_and_audits_before_and_after(document, pi, project):
    investigator, _ = ResearchProjectRole.objects.get_or_create(
        name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})
    annotator, _ = ResearchProjectRole.objects.get_or_create(
        name=PROJECT_ROLE_ANNOTATOR, defaults={"description": ""})
    run(set_document_visibility)(document=document, user=pi, request=None, roles=[investigator])

    run(set_document_visibility)(document=document, user=pi, request=None, roles=[annotator])

    assert list(document.visible_to_roles.all()) == [annotator]
    event = AuditLog.objects.filter(event_type=EVENT_TYPE_PROJECT_DOCUMENT_VISIBILITY_CHANGED).first()
    assert event.project == project
    assert event.metadata == {
        "project_document_id": str(document.id),
        "before_role_ids": [str(investigator.id)],
        "after_role_ids": [str(annotator.id)],
    }


def test_an_empty_role_set_means_all_members(document, pi):
    role, _ = ResearchProjectRole.objects.get_or_create(name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})
    run(set_document_visibility)(document=document, user=pi, request=None, roles=[role])

    run(set_document_visibility)(document=document, user=pi, request=None, roles=[])

    assert not document.visible_to_roles.exists()


def test_an_ordinary_member_may_not_change_visibility(document, project):
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)

    with pytest.raises(ProjectDocumentPermissionDenied):
        run(set_document_visibility)(document=document, user=annotator, request=None, roles=[])
