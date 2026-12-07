"""Project Document readers (#457): the version in force on a date, and who may see / manage a document."""
from datetime import UTC, date, datetime

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from contract.constants.research_project_role import (
    PROJECT_ROLE_ADMIN,
    PROJECT_ROLE_ANNOTATOR,
    PROJECT_ROLE_INVESTIGATOR,
    PROJECT_ROLE_PI,
)
from MiqaResearch.data.models import (
    ProjectDocument,
    ProjectDocumentVersion,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)
from MiqaResearch.readers.project_documents import (
    can_manage_project_documents,
    can_view_project_document,
    get_version_in_force,
    list_visible_project_documents,
)

User = get_user_model()
run = async_to_sync
pytestmark = pytest.mark.django_db


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Reader project", description="")


@pytest.fixture
def uploader(db):
    return User.objects.create_user(username="uploader", password="pw")


@pytest.fixture
def document(project, uploader):
    return ProjectDocument.objects.create(
        project=project, kind="participant_information", label="Info sheet", created_by=uploader)


def _version(document, uploader, valid_from, number, **extra):
    return ProjectDocumentVersion.objects.create(
        document=document, number=number, valid_from=valid_from, body_md="text", uploaded_by=uploader, **extra)


def _member(project, role_name, username=None, **user_fields):
    username = username or role_name.lower().replace(" ", "")
    user = User.objects.create_user(username=username, password="pw", **user_fields)
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    return user


# --- version in force ---------------------------------------------------------------------------

def test_no_versions_means_nothing_in_force(document):
    assert run(get_version_in_force)(document, date(2026, 6, 1)) is None


def test_the_latest_valid_from_on_or_before_the_date_is_in_force(document, uploader):
    _version(document, uploader, date(2026, 1, 1), 1)
    second = _version(document, uploader, date(2026, 3, 1), 2)
    _version(document, uploader, date(2026, 9, 1), 3)

    assert run(get_version_in_force)(document, date(2026, 3, 1)) == second
    assert run(get_version_in_force)(document, date(2026, 8, 31)) == second


def test_a_future_version_is_not_yet_in_force(document, uploader):
    first = _version(document, uploader, date(2026, 1, 1), 1)
    _version(document, uploader, date(2026, 9, 1), 2)

    assert run(get_version_in_force)(document, date(2026, 6, 1)) == first
    assert run(get_version_in_force)(document, date(2025, 12, 31)) is None


def test_a_backdated_upload_is_in_force_by_valid_from_not_upload_order(document, uploader):
    _version(document, uploader, date(2026, 5, 1), 1)
    backdated = _version(document, uploader, date(2026, 2, 1), 2)

    assert run(get_version_in_force)(document, date(2026, 3, 1)) == backdated
    assert (run(get_version_in_force)(document, date(2026, 6, 1))).number == 1


def test_a_version_deprecated_before_the_date_falls_back_to_the_previous_one(document, uploader):
    first = _version(document, uploader, date(2026, 1, 1), 1)
    _version(document, uploader, date(2026, 3, 1), 2, deprecated_at=datetime(2026, 4, 1, 12, tzinfo=UTC))

    assert run(get_version_in_force)(document, date(2026, 5, 1)) == first


def test_a_version_deprecated_after_the_date_was_still_in_force_then(document, uploader):
    second = _version(document, uploader, date(2026, 3, 1), 2, deprecated_at=datetime(2026, 4, 1, 12, tzinfo=UTC))

    assert run(get_version_in_force)(document, date(2026, 3, 15)) == second
    assert run(get_version_in_force)(document, date(2026, 4, 2)) is None


# --- visibility ---------------------------------------------------------------------------------

def test_every_member_sees_an_unrestricted_document(project, document):
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)

    assert run(can_view_project_document)(annotator, document)


def test_a_non_member_does_not_see_an_unrestricted_document(document):
    outsider = User.objects.create_user(username="outsider", password="pw")

    assert not run(can_view_project_document)(outsider, document)


def test_a_restricted_document_is_seen_only_by_the_listed_roles_and_managers(project, document):
    investigator_role, _ = ResearchProjectRole.objects.get_or_create(
        name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})
    document.visible_to_roles.add(investigator_role)
    investigator = _member(project, PROJECT_ROLE_INVESTIGATOR)
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)
    pi = _member(project, PROJECT_ROLE_PI)
    admin = _member(project, PROJECT_ROLE_ADMIN)

    assert run(can_view_project_document)(investigator, document)
    assert not run(can_view_project_document)(annotator, document)
    assert run(can_view_project_document)(pi, document)
    assert run(can_view_project_document)(admin, document)


def test_staff_and_superusers_always_see_a_restricted_document(project, document):
    role, _ = ResearchProjectRole.objects.get_or_create(name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})
    document.visible_to_roles.add(role)
    staff = User.objects.create_user(username="staff", password="pw", is_staff=True)
    superuser = User.objects.create_superuser(username="root", password="pw", email="r@example.org")

    assert run(can_view_project_document)(staff, document)
    assert run(can_view_project_document)(superuser, document)


def test_list_visible_project_documents_filters_by_visibility(project, document, uploader):
    role, _ = ResearchProjectRole.objects.get_or_create(name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})
    hidden = ProjectDocument.objects.create(
        project=project, kind="custom", label="Internal", created_by=uploader)
    hidden.visible_to_roles.add(role)
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)

    assert run(list_visible_project_documents)(annotator, project) == [document]


# --- management ---------------------------------------------------------------------------------

def test_who_may_manage_project_documents(project):
    pi = _member(project, PROJECT_ROLE_PI)
    admin = _member(project, PROJECT_ROLE_ADMIN)
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)
    staff = User.objects.create_user(username="staff", password="pw", is_staff=True)
    superuser = User.objects.create_superuser(username="root", password="pw", email="r@example.org")

    assert run(can_manage_project_documents)(pi, project)
    assert run(can_manage_project_documents)(admin, project)
    assert run(can_manage_project_documents)(staff, project)
    assert run(can_manage_project_documents)(superuser, project)
    assert not run(can_manage_project_documents)(annotator, project)


def test_the_archive_custodian_hook_grants_full_visibility(monkeypatch, project, document):
    """#451 fills in the real custodian check; until then the hook is false for everyone."""
    from MiqaResearch.readers import project_documents

    role, _ = ResearchProjectRole.objects.get_or_create(name=PROJECT_ROLE_INVESTIGATOR, defaults={"description": ""})
    document.visible_to_roles.add(role)
    annotator = _member(project, PROJECT_ROLE_ANNOTATOR)
    assert not run(can_view_project_document)(annotator, document)

    async def _custodian(user, project_id):
        return True

    monkeypatch.setattr(project_documents, "_is_archive_custodian", _custodian)

    assert run(can_view_project_document)(annotator, document)
