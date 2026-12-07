"""Django admin is the only hard-delete path for Project Documents and Versions (#457): superuser only."""
import os
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import Client
from django.urls import reverse

from MiqaResearch.data.models import ProjectDocument, ProjectDocumentVersion, ResearchProject

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _media_root(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def uploader():
    return User.objects.create_user(username="uploader", password="pw")


@pytest.fixture
def document(uploader):
    project = ResearchProject.objects.create(name="Admin docs project", description="")
    return ProjectDocument.objects.create(project=project, kind="custom", label="Doc", created_by=uploader)


@pytest.fixture
def version(document, uploader):
    return ProjectDocumentVersion.objects.create(
        document=document, number=1, valid_from=date(2026, 1, 1), uploaded_by=uploader,
        file=ContentFile(b"bytes", name="a.pdf"), original_filename="a.pdf", size=5, sha256="0" * 64)


def _client(**user_fields):
    client = Client()
    client.force_login(User.objects.create_user(username="admin-user", password="pw", **user_fields))
    return client


def _superuser_client():
    return _client(is_staff=True, is_superuser=True)


def test_superuser_hard_deletes_a_version_and_its_stored_file(version, django_capture_on_commit_callbacks):
    path = version.file.path

    with django_capture_on_commit_callbacks(execute=True):
        _superuser_client().post(
            reverse("admin:data_projectdocumentversion_delete", args=[version.id]), {"post": "yes"})

    assert not ProjectDocumentVersion.objects.exists()
    assert not os.path.exists(path)


def test_superuser_hard_deletes_a_document_with_its_versions_and_files(
        document, version, django_capture_on_commit_callbacks):
    path = version.file.path

    with django_capture_on_commit_callbacks(execute=True):
        _superuser_client().post(
            reverse("admin:data_projectdocument_delete", args=[document.id]), {"post": "yes"})

    assert not ProjectDocument.objects.exists()
    assert not ProjectDocumentVersion.objects.exists()
    assert not os.path.exists(path)


def test_bulk_delete_selected_in_admin_also_hard_deletes_for_a_superuser(document, version):
    _superuser_client().post(reverse("admin:data_projectdocument_changelist"), {
        "action": "delete_selected", "_selected_action": [str(document.id)], "post": "yes"})

    assert not ProjectDocument.objects.exists()


def test_non_superuser_staff_cannot_delete(document, version):
    client = _client(is_staff=True)

    client.post(reverse("admin:data_projectdocument_delete", args=[document.id]), {"post": "yes"})
    client.post(reverse("admin:data_projectdocumentversion_delete", args=[version.id]), {"post": "yes"})

    assert ProjectDocument.objects.exists()
    assert ProjectDocumentVersion.objects.exists()
