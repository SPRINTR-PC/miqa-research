"""Project Document / Document Version data rules (#457): file XOR markdown, one version per valid-from,
immutable content, no user-reachable delete."""
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from MiqaResearch.data.models import ProjectDocument, ProjectDocumentVersion, ResearchProject

User = get_user_model()


@pytest.fixture
def user(db):
    return User.objects.create_user(username="uploader", password="pw")


@pytest.fixture
def document(db, user):
    project = ResearchProject.objects.create(name="Docs project", description="")
    return ProjectDocument.objects.create(
        project=project, kind="ethics_approval", label="Ethics", created_by=user)


def _markdown_version(document, user, number=1, valid_from=date(2026, 1, 1), **extra):
    return ProjectDocumentVersion.objects.create(
        document=document, number=number, valid_from=valid_from, body_md="# Text", uploaded_by=user, **extra)


def test_a_markdown_version_is_stored(document, user):
    version = _markdown_version(document, user)

    assert version.body_md == "# Text"
    assert not version.file


def test_a_file_version_is_stored(document, user):
    version = ProjectDocumentVersion.objects.create(
        document=document, number=1, valid_from=date(2026, 1, 1), uploaded_by=user,
        file=ContentFile(b"pdf bytes", name="approval.pdf"), original_filename="approval.pdf",
        content_type="application/pdf", size=9, sha256="a" * 64)

    assert version.file.name.startswith(f"PROJECT_DOCUMENTS/{document.project_id}/{document.id}/1/")
    assert version.file.read() == b"pdf bytes"


def test_a_version_with_neither_file_nor_markdown_is_rejected(document, user):
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectDocumentVersion.objects.create(
            document=document, number=1, valid_from=date(2026, 1, 1), uploaded_by=user)


def test_a_version_with_both_file_and_markdown_is_rejected(document, user):
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectDocumentVersion.objects.create(
            document=document, number=1, valid_from=date(2026, 1, 1), uploaded_by=user, body_md="x",
            file=ContentFile(b"x", name="a.txt"))


def test_valid_from_is_unique_per_document(document, user):
    _markdown_version(document, user, number=1)

    with pytest.raises(IntegrityError), transaction.atomic():
        _markdown_version(document, user, number=2)


def test_the_same_valid_from_is_allowed_in_another_document(document, user):
    _markdown_version(document, user)
    other = ProjectDocument.objects.create(
        project=document.project, kind="custom", label="Other", created_by=user)

    _markdown_version(other, user)


@pytest.mark.parametrize("field,value", [("body_md", "changed"), ("valid_from", date(2027, 1, 1))])
def test_version_content_is_immutable(document, user, field, value):
    version = _markdown_version(document, user)
    setattr(version, field, value)

    with pytest.raises(ValidationError):
        version.save()


def test_a_versions_change_note_can_be_updated(document, user):
    version = _markdown_version(document, user)
    version.change_note = "typo in title"

    version.save(update_fields=["change_note"])

    version.refresh_from_db()
    assert version.change_note == "typo in title"


def test_a_document_cannot_be_deleted_by_a_user(document):
    with pytest.raises(ValidationError):
        document.delete()
    with pytest.raises(ValidationError):
        ProjectDocument.objects.all().delete()


def test_a_version_cannot_be_deleted_by_a_user(document, user):
    _markdown_version(document, user)
    version = ProjectDocumentVersion.objects.get()

    with pytest.raises(ValidationError):
        version.delete()
    with pytest.raises(ValidationError):
        ProjectDocumentVersion.objects.all().delete()


def test_deleting_the_project_is_blocked_while_it_has_documents(document):
    with pytest.raises(ProtectedError):
        document.project.delete()
