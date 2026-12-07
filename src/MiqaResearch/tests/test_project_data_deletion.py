"""Archived Project data deletion (#456, spec #449, ADR 0038): the eligibility matrix, category coverage and
survivors, resumability after a mid-run failure, unarchive blocked once started, audit events and counts."""
import datetime
import os
from datetime import date

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from contract.constants.audit_log import (
    DATA_ACCESS_EVENT_TYPES,
    EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED,
    EVENT_TYPE_PROJECT_DATA_DELETION_FAILED,
    EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED,
)
from MiqaResearch.actions import project_data_deletion as deletion_actions
from MiqaResearch.actions.client_bindings import issue_client
from MiqaResearch.actions.project_archive import UnarchiveBlocked, unarchive_project
from MiqaResearch.actions.project_data_deletion import (
    DataDeletionNotAllowed,
    DeletionNoteRequired,
    request_project_data_deletion,
    run_project_data_deletion,
)
from MiqaResearch.data.models import (
    AuditLog,
    ClientBinding,
    Clinic,
    Concept,
    DerivedObjectProvenance,
    DicomFile,
    DicomSeries,
    EtlJob,
    EtlJobInput,
    EtlProcessedFile,
    Measurement,
    ParticipantConsent,
    ParticipantConsentType,
    ParticipantInformationMapping,
    ParticipantKey,
    PipelineBinding,
    ProjectArchive,
    ProjectDataDeletion,
    ProjectDocumentVersion,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
    StudyParticipant,
    VisitOccurrence,
)
from MiqaResearch.readers.project_data_deletion import (
    BLOCK_DATE_NOT_REACHED,
    BLOCK_NO_DATE,
    BLOCK_NOT_ALLOWED,
    BLOCK_NOT_ARCHIVED,
    BLOCK_RUN_OPEN,
    decide_data_deletion,
    get_data_deleted_at,
)
from tests.dicom_fixtures import build_ct_image
from tests.test_annotations_api import _ingest
from tests.test_project_guard import _binding, _pi_version

User = get_user_model()
TODAY = date(2026, 6, 1)


@pytest.fixture(autouse=True)
def _settings(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.FERNET_KEY = b"EiGdHopiKZdBZwVCP4dVJitPrrDnOuGAd94W4EZpwQc="
    settings.SENSITIVE_DATA_HASH_KEY = "H2QCB14temR-C2JnLORSE5TxPwLd8iy3YygNPQ-corA="


@pytest.fixture(autouse=True)
def _no_queue(monkeypatch):
    """The run is invoked directly; queueing is not under test here."""
    monkeypatch.setattr(deletion_actions, "_enqueue_run", lambda deletion_id: None)


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Alpha", description="d")


@pytest.fixture
def custodian(db):
    return User.objects.create_user(username="custodian", password="pw")


@pytest.fixture
def superuser(db):
    return User.objects.create_user(username="root", password="pw", is_superuser=True)


def archive(project, custodian, *, eligible=datetime.date(2020, 1, 1)):
    return ProjectArchive.objects.create(
        project=project, archived_by=custodian, reason_md="done", custodian=custodian, deletion_eligible_date=eligible)


def request_deletion(project, user, note="retention ended"):
    return async_to_sync(request_project_data_deletion)(project=project, requested_by=user, note_md=note)


# --- eligibility matrix ----------------------------------------------------------------------------------------

def _decide(**overrides):
    kwargs = dict(
        is_custodian=True, is_superuser=False, is_archived=True, open_run=False,
        deletion_eligible_date=date(2026, 5, 1), today=TODAY) | overrides
    return decide_data_deletion(**kwargs)


@pytest.mark.parametrize("who", [dict(is_custodian=True), dict(is_custodian=False, is_superuser=True)])
@pytest.mark.parametrize(
    ("eligible", "reason"),
    [(None, BLOCK_NO_DATE), (date(2026, 6, 2), BLOCK_DATE_NOT_REACHED), (date(2026, 6, 1), None),
     (date(2026, 5, 1), None)])
def test_custodian_and_superuser_need_a_date_that_is_set_and_reached(who, eligible, reason):
    decision = _decide(deletion_eligible_date=eligible, **who)

    assert decision.reason == reason
    assert decision.allowed is (reason is None)


def test_staff_and_ordinary_members_such_as_a_pi_are_never_allowed():
    assert _decide(is_custodian=False, is_superuser=False).reason == BLOCK_NOT_ALLOWED


def test_the_project_must_be_archived_and_without_an_open_run():
    assert _decide(is_archived=False).reason == BLOCK_NOT_ARCHIVED
    assert _decide(open_run=True).reason == BLOCK_RUN_OPEN


def test_a_null_date_blocks_a_superuser_too(project, superuser, custodian):
    archive(project, custodian, eligible=None)

    with pytest.raises(DataDeletionNotAllowed) as blocked:
        request_deletion(project, superuser)

    assert blocked.value.reason == BLOCK_NO_DATE
    assert not ProjectDataDeletion.objects.exists()


def test_the_request_refuses_a_user_who_is_neither_custodian_nor_superuser(project, custodian):
    archive(project, custodian)
    staff = User.objects.create_user(username="staff", password="pw", is_staff=True)

    with pytest.raises(DataDeletionNotAllowed) as blocked:
        request_deletion(project, staff)

    assert blocked.value.reason == BLOCK_NOT_ALLOWED


def test_the_request_refuses_a_project_that_is_not_archived(project, superuser):
    with pytest.raises(DataDeletionNotAllowed) as blocked:
        request_deletion(project, superuser)

    assert blocked.value.reason == BLOCK_NOT_ARCHIVED


def test_the_request_needs_a_note(project, custodian):
    archive(project, custodian)

    with pytest.raises(DeletionNoteRequired):
        request_deletion(project, custodian, note="  ")


def test_a_second_request_is_refused_while_one_is_open(project, custodian):
    archive(project, custodian)
    request_deletion(project, custodian)

    with pytest.raises(DataDeletionNotAllowed) as blocked:
        request_deletion(project, custodian)

    assert blocked.value.reason == BLOCK_RUN_OPEN


def test_the_request_records_a_pending_row_and_audits_the_planned_counts(project, custodian):
    archive(project, custodian)

    row = request_deletion(project, custodian, note="Retention ended 2026")

    assert (row.status, row.note_md, row.requested_by) == ("pending", "Retention ended 2026", custodian)
    event = AuditLog.objects.get(event_type=EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED)
    assert event.project == project
    assert event.metadata["deletion_id"] == str(row.pk)
    assert event.metadata["counts"]["participants"] == 0


def test_deletion_audit_events_are_in_the_long_retention_class():
    assert {
        EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED, EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED,
        EVENT_TYPE_PROJECT_DATA_DELETION_FAILED} <= DATA_ACCESS_EVENT_TYPES


# --- category coverage and survivors ---------------------------------------------------------------------------

def _populate(project, user, tmp_path):
    """One of everything a project holds, plus the things that must survive."""
    ct = _ingest(project, tmp_path, build_ct_image(), "ct.dcm")
    key = ct.series.study.participant_key
    participant = StudyParticipant.objects.create(alias1="P-1", research_project=project)
    key.study_participant = participant
    key.save()
    site = Clinic.objects.create(clinic_code="S1", clinic_name="Site 1")
    consent_type = ParticipantConsentType.objects.create(label="Participation", research_project=project)
    ParticipantConsent.objects.create(
        study_participant=participant, consent_signed_date=timezone.now(), clinic=site, consent_type=consent_type)
    concept = Concept.objects.create(
        concept_name="Weight", vocabulary_id="LOINC", concept_class_id="Obs", concept_code="1",
        valid_start_date=date(2000, 1, 1), valid_end_date=date(2099, 12, 31))
    visit = VisitOccurrence.objects.create(
        person=participant, visit_start_date=date(2026, 1, 1), visit_end_date=date(2026, 1, 2))
    Measurement.objects.create(
        person=participant, measurement_concept=concept, measurement_date=date(2026, 1, 1),
        measurement_type_concept=concept, visit_occurrence=visit)
    # an annotation chain of two versions, each its own series in the CT's study
    first_series = DicomSeries.objects.create(study=ct.series.study, series_instance_uid="9.1", modality="SR")
    second_series = DicomSeries.objects.create(study=ct.series.study, series_instance_uid="9.2", modality="SR")
    first = DerivedObjectProvenance.objects.create(series=first_series, kind="annotation", source="viewer")
    DerivedObjectProvenance.objects.create(
        series=second_series, kind="annotation", source="viewer", predecessor=first, version=2)
    binding = _binding(project)
    job = EtlJob.objects.create(binding=binding, script_version=binding.script_version, status="succeeded")
    EtlJobInput.objects.create(
        job=job, bucket="incoming", key="a.csv", sha256="a" * 64, size_bytes=1, raw_bucket_key="raw/a.csv")
    EtlProcessedFile.objects.create(binding=binding, bucket="incoming", key="a.csv")
    async_to_sync(issue_client)(project=project, user=user, request=None, name="c")
    project.dicom_hashuid_salt_key = "salt"
    project.save()
    return ct


class _FakeS3:
    def __init__(self):
        self.deleted = []

    def delete_object(self, *, Bucket, Key):  # noqa: N803
        self.deleted.append((Bucket, Key))


@pytest.fixture
def raw_s3(monkeypatch):
    client = _FakeS3()
    monkeypatch.setattr(deletion_actions, "build_storage_client", lambda storage: client)
    return client


def test_a_run_deletes_every_category_and_keeps_the_shell(project, custodian, superuser, tmp_path, raw_s3):
    role = ResearchProjectRole.objects.create(name="Viewer-x", description="d")
    ResearchProjectUserRoleMap.objects.create(user=custodian, project=project, role=role)
    ct = _populate(project, custodian, tmp_path)
    blob = ct.file.path
    other = ResearchProject.objects.create(name="Other", description="d")
    other_ct = _ingest(other, tmp_path, build_ct_image(
        study_instance_uid="2.1", series_instance_uid="2.2", sop_instance_uid="2.3", patient_id="OTHER"), "o.dcm")
    archive(project, custodian)
    binding = PipelineBinding.objects.get(project=project, raw_bucket="raw")
    planned_participants = StudyParticipant.objects.filter(research_project=project).count()
    assert planned_participants >= 1

    run = run_project_data_deletion(request_deletion(project, superuser).pk)

    assert run.status == "completed"
    assert run.counts["dicom_files"] == 1
    assert run.counts["annotations"] == 2
    assert run.counts["participants"] == planned_participants
    assert run.counts["consents"] == 1
    assert run.counts["measurements"] == 1
    assert run.counts["visits"] == 1
    assert run.counts["etl_raw_copies"] == 1
    assert run.counts["api_clients"] == 1
    assert run.counts["pseudonymisation_salt"] == 1
    assert raw_s3.deleted == [(binding.raw_bucket, "raw/a.csv")]
    assert not os.path.exists(blob)
    assert not DicomFile.objects.filter(research_project=project).exists()
    assert not DicomSeries.objects.filter(study__participant_key__project=project).exists()
    assert not ParticipantKey.objects.filter(project=project).exists()
    assert not StudyParticipant.objects.filter(research_project=project).exists()
    assert not EtlJob.objects.filter(binding__project=project).exists()
    assert not EtlProcessedFile.objects.exists()
    assert not ClientBinding.objects.filter(research_project=project).exists()
    assert not Measurement.objects.exists()
    assert not ParticipantConsent.objects.exists()
    project.refresh_from_db()
    assert not project.dicom_hashuid_salt_key
    # survivors
    assert ResearchProjectUserRoleMap.objects.filter(project=project).exists()
    assert PipelineBinding.objects.filter(project=project).exists()
    assert ParticipantConsentType.objects.filter(research_project=project).exists()
    assert ProjectArchive.objects.filter(project=project).exists()
    assert AuditLog.objects.filter(event_type=EVENT_TYPE_PROJECT_DATA_DELETION_REQUESTED).exists()
    # another project is untouched
    assert DicomFile.objects.filter(pk=other_ct.pk).exists()
    assert ParticipantKey.objects.filter(project=other).exists()


def test_completion_is_audited_with_counts_and_sets_the_data_deleted_state(project, custodian, tmp_path, raw_s3):
    _populate(project, custodian, tmp_path)
    archive(project, custodian)
    assert async_to_sync(get_data_deleted_at)(project) is None

    run = run_project_data_deletion(request_deletion(project, custodian).pk)

    event = AuditLog.objects.get(event_type=EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED)
    assert event.metadata["counts"] == run.counts
    assert async_to_sync(get_data_deleted_at)(project) == run.finished_at


def test_consents_and_participant_information_mappings_go_but_the_document_version_stays(
        project, custodian, superuser):
    version = _pi_version(project, superuser)
    ParticipantInformationMapping.objects.create(
        project=project, source_label="v1", document_version=version, created_by=custodian, updated_by=custodian)
    participant = StudyParticipant.objects.create(alias1="P-9", research_project=project)
    ParticipantConsent.objects.create(
        study_participant=participant, consent_signed_date=timezone.now(),
        clinic=Clinic.objects.create(clinic_code="S9", clinic_name="Site 9"),
        consent_type=ParticipantConsentType.objects.create(label="Participation", research_project=project),
        participant_information_document_version=version)
    archive(project, custodian)

    run = run_project_data_deletion(request_deletion(project, custodian).pk)

    assert run.status == "completed"
    assert (run.counts["consents"], run.counts["participant_information_mappings"]) == (1, 1)
    assert not ParticipantInformationMapping.objects.exists()
    assert ProjectDocumentVersion.objects.filter(pk=version.pk).exists()


# --- resumable -------------------------------------------------------------------------------------------------

def test_a_failed_run_is_recorded_and_a_new_run_continues(project, custodian, tmp_path, raw_s3, monkeypatch):
    _populate(project, custodian, tmp_path)
    archive(project, custodian)

    def broken(storage):
        raise RuntimeError("bucket unreachable")

    monkeypatch.setattr(deletion_actions, "build_storage_client", broken)
    failed = run_project_data_deletion(request_deletion(project, custodian).pk)

    assert failed.status == "failed"
    assert "bucket unreachable" in failed.error
    assert failed.counts["annotations"] == 2
    assert "etl_jobs" not in failed.counts
    assert not StudyParticipant.objects.filter(research_project=project).exists()
    assert EtlJobInput.objects.filter(raw_bucket_key="raw/a.csv").exists()
    assert AuditLog.objects.filter(event_type=EVENT_TYPE_PROJECT_DATA_DELETION_FAILED).exists()

    monkeypatch.setattr(deletion_actions, "build_storage_client", lambda storage: raw_s3)
    resumed = run_project_data_deletion(request_deletion(project, custodian, note="retry").pk)

    assert resumed.status == "completed"
    assert resumed.counts["annotations"] == 0
    assert resumed.counts["etl_raw_copies"] == 1
    assert not EtlJob.objects.filter(binding__project=project).exists()
    assert ProjectDataDeletion.objects.filter(project=project).count() == 2


def test_running_a_row_twice_does_nothing_the_second_time(project, custodian):
    archive(project, custodian)
    row = request_deletion(project, custodian)
    run_project_data_deletion(row.pk)
    before = ProjectDataDeletion.objects.get(pk=row.pk)

    again = run_project_data_deletion(row.pk)

    assert again.finished_at == before.finished_at
    assert AuditLog.objects.filter(event_type=EVENT_TYPE_PROJECT_DATA_DELETION_COMPLETED).count() == 1


# --- unarchive blocked -----------------------------------------------------------------------------------------

def test_unarchive_is_blocked_once_a_deletion_has_started(project, custodian):
    archive(project, custodian)
    request_deletion(project, custodian)

    with pytest.raises(UnarchiveBlocked):
        async_to_sync(unarchive_project)(project=project, unarchived_by=custodian, reason_md="oops")


# --- the Archive section ---------------------------------------------------------------------------------------

DELETE_URL = "dashboard_tab_project_settings_data_deletion"
HTMX = {"HTTP_HX_REQUEST": "true"}


def _member(project, username, role_name="Investigator", **flags):
    user = User.objects.create_user(username=username, password="pw", **flags)
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    return user


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _section_url(project):
    return reverse("dashboard_tab_project_settings_content", args=[project.id]) + "?section=archive"


def _post_url(project):
    return reverse(DELETE_URL, args=[project.id])


def _confirmation(project, **overrides):
    return {"confirm_name": project.name, "irreversible": "on", "note_md": "retention ended"} | overrides


def test_the_custodian_sees_counts_and_the_confirmation_form_once_eligible(project):
    custodian = _member(project, "custodian")
    archive(project, custodian)

    body = _client(custodian).get(_section_url(project), **HTMX).content.decode()

    assert 'id="data-deletion"' in body
    assert "Participants: " in body


def test_the_form_is_replaced_by_the_reason_while_the_date_is_not_reached(project):
    custodian = _member(project, "custodian")
    archive(project, custodian, eligible=datetime.date(2099, 1, 1))

    body = _client(custodian).get(_section_url(project), **HTMX).content.decode()

    assert 'id="data-deletion"' not in body
    assert 'id="data-deletion-blocked"' in body


def test_a_pi_sees_no_deletion_controls_and_cannot_post(project, custodian):
    archive(project, custodian)
    pi = _member(project, "pi", role_name="PI")

    body = _client(pi).get(_section_url(project), **HTMX).content.decode()
    response = _client(pi).post(_post_url(project), _confirmation(project), **HTMX)

    assert 'id="data-deletion"' not in body
    assert response.status_code == 404
    assert not ProjectDataDeletion.objects.exists()


def test_a_wrong_name_or_unticked_box_starts_nothing(project):
    custodian = _member(project, "custodian")
    archive(project, custodian)

    wrong = _client(custodian).post(_post_url(project), _confirmation(project, confirm_name="nope"), **HTMX)
    unticked = _client(custodian).post(_post_url(project), _confirmation(project, irreversible=""), **HTMX)

    assert "does not match" in wrong.content.decode()
    assert "Tick the box" in unticked.content.decode()
    assert not ProjectDataDeletion.objects.exists()


def test_a_valid_confirmation_records_the_run(project):
    custodian = _member(project, "custodian")
    archive(project, custodian)

    response = _client(custodian).post(_post_url(project), _confirmation(project), **HTMX)

    assert response.status_code == 200
    assert ProjectDataDeletion.objects.get().requested_by == custodian
    assert 'id="data-deletion-runs"' in response.content.decode()
    assert 'name="reason_md"' not in response.content.decode()


def test_the_data_deleted_state_shows_in_the_summary_and_the_header(project):
    custodian = _member(project, "custodian")
    archive(project, custodian)
    run_project_data_deletion(request_deletion(project, custodian).pk)
    client = _client(custodian)

    summary = client.get(_section_url(project), **HTMX).content.decode()
    header = client.get(reverse("dashboard_tab_project_settings", args=[project.id])).content.decode()

    assert 'id="data-deleted-summary"' in summary
    assert 'id="project-data-deleted-chip"' in header
