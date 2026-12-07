"""Archive / unarchive a Research Project (#451, spec #449): the append-only ProjectArchive record, its constraint,
the actions' preconditions and audit events, and the derived `is_archived`."""
import datetime

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone

from contract.constants.audit_log import (
    DATA_ACCESS_EVENT_TYPES,
    EVENT_TYPE_PROJECT_ARCHIVED,
    EVENT_TYPE_PROJECT_UNARCHIVED,
)
from MiqaResearch.actions.project_archive import (
    ConsentProjectNotArchivable,
    CustodianRequired,
    InvalidCustodian,
    ProjectAlreadyArchived,
    ProjectNotArchived,
    UnarchiveBlocked,
    archive_project,
    unarchive_project,
    update_archive_settings,
)
from MiqaResearch.data.models import (
    AuditLog,
    ProjectArchive,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
)
from MiqaResearch.readers.project_archive import get_archive_history, is_project_archived

User = get_user_model()


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Alpha", description="d")


@pytest.fixture
def pi(db, project):
    user = User.objects.create_user(username="pi", password="pw")
    _give_role(user, project)
    return user


def _give_role(user, project, role_name="PI"):
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)


def _archive_kwargs(project, user, **extra):
    return dict(
        project=project, archived_by=user, reason_md="r", custodian=user, deletion_eligible_date=None,
        monitor_inclusion=True) | extra


def _open_row(project, user):
    return ProjectArchive.objects.create(project=project, archived_by=user, reason_md="r", custodian=user)


@pytest.mark.django_db
def test_a_second_open_archive_row_for_a_project_is_rejected(project, pi):
    _open_row(project, pi)

    with pytest.raises(IntegrityError), transaction.atomic():
        _open_row(project, pi)


@pytest.mark.django_db
def test_a_new_row_is_allowed_once_the_earlier_one_is_closed(project, pi):
    first = _open_row(project, pi)
    first.unarchived_at, first.unarchived_by, first.unarchive_reason_md = timezone.now(), pi, "oops"
    first.save()

    _open_row(project, pi)

    assert ProjectArchive.objects.filter(project=project).count() == 2


@pytest.mark.django_db
def test_monitor_inclusion_defaults_to_true(project):
    assert project.monitor_inclusion is True


@pytest.mark.django_db(transaction=True)
async def test_archive_records_the_row_and_derives_is_archived(project, pi):
    assert not await is_project_archived(project)

    await archive_project(**_archive_kwargs(
        project, pi, reason_md="Done **now**", deletion_eligible_date=datetime.date(2099, 1, 1),
        monitor_inclusion=False))

    assert await is_project_archived(project)
    row = await ProjectArchive.objects.aget(project=project)
    assert (row.reason_md, row.archived_by_id, row.custodian_id, row.deletion_eligible_date) == (
        "Done **now**", pi.pk, pi.pk, datetime.date(2099, 1, 1))
    assert (await ResearchProject.objects.aget(pk=project.pk)).monitor_inclusion is False


@pytest.mark.django_db(transaction=True)
async def test_archive_writes_a_ten_year_class_audit_event(project, pi):
    await archive_project(**_archive_kwargs(project, pi))

    event = await AuditLog.objects.aget(event_type=EVENT_TYPE_PROJECT_ARCHIVED)
    assert (event.user_id, event.project_id) == (pi.pk, project.pk)
    assert EVENT_TYPE_PROJECT_ARCHIVED in DATA_ACCESS_EVENT_TYPES
    assert EVENT_TYPE_PROJECT_UNARCHIVED in DATA_ACCESS_EVENT_TYPES


@pytest.mark.django_db(transaction=True)
async def test_archiving_twice_is_refused(project, pi):
    await archive_project(**_archive_kwargs(project, pi))

    with pytest.raises(ProjectAlreadyArchived):
        await archive_project(**_archive_kwargs(project, pi))


@pytest.mark.django_db(transaction=True)
async def test_archive_requires_a_custodian(project, pi):
    with pytest.raises(CustodianRequired):
        await archive_project(**_archive_kwargs(project, pi, custodian=None))


@pytest.mark.django_db(transaction=True)
async def test_archive_refuses_a_custodian_without_a_role_on_the_project(project, pi):
    outsider = await User.objects.acreate(username="outsider")

    with pytest.raises(InvalidCustodian):
        await archive_project(**_archive_kwargs(project, pi, custodian=outsider))

    assert not await is_project_archived(project)


@pytest.mark.django_db(transaction=True)
async def test_archive_refuses_an_inactive_custodian(project, pi):
    await User.objects.filter(pk=pi.pk).aupdate(is_active=False)

    with pytest.raises(InvalidCustodian):
        await archive_project(**_archive_kwargs(project, pi))


@pytest.mark.django_db(transaction=True)
async def test_update_archive_settings_refuses_an_invalid_custodian(project, pi):
    await archive_project(**_archive_kwargs(project, pi))
    outsider = await User.objects.acreate(username="outsider")

    with pytest.raises(InvalidCustodian):
        await update_archive_settings(
            project=project, edited_by=pi, custodian=outsider, deletion_eligible_date=None, monitor_inclusion=True)

    assert (await ProjectArchive.objects.aget(project=project)).custodian_id == pi.pk


@pytest.mark.django_db(transaction=True)
async def test_the_consent_project_cannot_be_archived(project, pi):
    with override_settings(TASK_CONSENT_RESEARCH_PROJECT_NAME="Alpha"), pytest.raises(ConsentProjectNotArchivable):
        await archive_project(**_archive_kwargs(project, pi))

    assert not await is_project_archived(project)


@pytest.mark.django_db(transaction=True)
async def test_unarchive_closes_the_row_and_keeps_history(project, pi):
    await archive_project(**_archive_kwargs(project, pi, reason_md="first"))

    await unarchive_project(project=project, unarchived_by=pi, reason_md="mistake")

    assert not await is_project_archived(project)
    event = await AuditLog.objects.aget(event_type=EVENT_TYPE_PROJECT_UNARCHIVED)
    assert event.project_id == project.pk
    await archive_project(**_archive_kwargs(project, pi, reason_md="second"))
    history = await get_archive_history(project)
    assert [row.reason_md for row in history] == ["second", "first"]
    assert history[1].unarchive_reason_md == "mistake"


@pytest.mark.django_db(transaction=True)
async def test_unarchive_of_an_active_project_is_refused(project, pi):
    with pytest.raises(ProjectNotArchived):
        await unarchive_project(project=project, unarchived_by=pi, reason_md="x")


@pytest.mark.django_db(transaction=True)
async def test_unarchive_is_blocked_once_data_deletion_has_started(project, pi, monkeypatch):
    await archive_project(**_archive_kwargs(project, pi))

    async def started(_project):
        return True

    monkeypatch.setattr("MiqaResearch.actions.project_archive.has_data_deletion_started", started)

    with pytest.raises(UnarchiveBlocked):
        await unarchive_project(project=project, unarchived_by=pi, reason_md="x")

    assert await is_project_archived(project)
