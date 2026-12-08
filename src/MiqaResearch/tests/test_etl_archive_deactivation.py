"""Archive deactivates ETL (#453, spec #449, ADR 0037): Binding `active` flag, project deactivator registry,
loader/runner/retry guards. A running Job finishes its sandbox but fails at load with `project_archived`."""
import json
from datetime import date

import boto3
import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from moto import mock_aws

from contract.constants.etl import (
    ETL_JOB_STATUS_FAILED,
    ETL_JOB_STATUS_PENDING,
    ETL_JOB_STATUS_RUNNING,
    ETL_SCRIPT_ORIGIN_CUSTOM,
)
from MiqaResearch.actions import project_deactivators
from MiqaResearch.actions.etl import bindings as binding_actions
from MiqaResearch.actions.project_archive import archive_project, unarchive_project
from MiqaResearch.actions.project_guard import ProjectArchived
from MiqaResearch.data.models import (
    Concept,
    EtlJob,
    EtlJobInput,
    EtlLocationGrant,
    EtlScript,
    EtlScriptVersion,
    Measurement,
    PipelineBinding,
    ProjectArchive,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
    StudyParticipant,
)
from MiqaResearch.etl_datatypes import load_jsonl
from MiqaResearch.etl_sandbox import SandboxRunResult
from MiqaResearch.readers.project_archive import is_project_archived_sync
from MiqaResearch.tasks.etl_orchestrator import polling, retry, runner, tasks
from mires_etl import contract

User = get_user_model()


@pytest.fixture(autouse=True)
def _settings(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.FERNET_KEY = b"EiGdHopiKZdBZwVCP4dVJitPrrDnOuGAd94W4EZpwQc="
    settings.SENSITIVE_DATA_HASH_KEY = "H2QCB14temR-C2JnLORSE5TxPwLd8iy3YygNPQ-corA="
    settings.ETL_S3_ENDPOINT_URL = None
    settings.ETL_S3_REGION_NAME = "us-east-1"
    settings.ETL_S3_ACCESS_KEY_ID = "testing"
    settings.ETL_S3_SECRET_ACCESS_KEY = "testing"
    settings.ETL_JOB_MAX_AUTO_RETRIES = 3


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Frozen ETL", description="")


@pytest.fixture
def user(db):
    return User.objects.create_user(username="actor", password="pw", is_superuser=True)


@pytest.fixture
def script_version(project):
    script = EtlScript.objects.create(
        name="Weight", origin=ETL_SCRIPT_ORIGIN_CUSTOM, project=project, datatype_name="measurement")
    return EtlScriptVersion.objects.create(
        script=script, version=1, source=SimpleUploadedFile("s.py", b"x"), sha256="0" * 64, image_key="python-etl-v1")


@pytest.fixture
def binding(project, script_version):
    return PipelineBinding.objects.create(
        project=project, source_bucket="incoming", source_prefix="redcap/", script_version=script_version,
        raw_bucket="raw", raw_prefix="redcap/")


def archive(project, user):
    role, _ = ResearchProjectRole.objects.get_or_create(name="PI", defaults={"description": "PI"})
    ResearchProjectUserRoleMap.objects.get_or_create(user=user, project=project, role=role)
    return async_to_sync(archive_project)(
        project=project, archived_by=user, reason_md="done", custodian=user, deletion_eligible_date=None,
        monitor_inclusion=True)


def unarchive(project, user):
    async_to_sync(unarchive_project)(project=project, unarchived_by=user, reason_md="oops")


def _job(binding, status=ETL_JOB_STATUS_PENDING):
    job = EtlJob.objects.create(binding=binding, script_version=binding.script_version, status=status)
    EtlJobInput.objects.create(job=job, bucket="incoming", key="redcap/a.csv", sha256="0" * 64, size_bytes=4)
    return job


# --- archive deactivates bindings and cancels pending jobs ------------------------------------------------------

def test_archive_sets_bindings_inactive_and_cancels_pending_jobs(project, user, binding):
    assert binding.active is True
    pending = _job(binding)

    archive(project, user)

    binding.refresh_from_db()
    pending.refresh_from_db()
    assert binding.active is False
    assert pending.status == ETL_JOB_STATUS_FAILED
    assert "project_archived" in pending.log


def test_archive_leaves_other_projects_alone(project, user, binding, script_version):
    other = ResearchProject.objects.create(name="Other", description="")
    other_binding = PipelineBinding.objects.create(
        project=other, source_bucket="b2", source_prefix="", script_version=script_version,
        raw_bucket="raw", raw_prefix="")
    archive(project, user)
    other_binding.refresh_from_db()
    assert other_binding.active is True


def test_unarchive_leaves_bindings_inactive_and_re_enabling_works(project, user, binding):
    archive(project, user)
    unarchive(project, user)
    binding.refresh_from_db()
    assert binding.active is False

    async_to_sync(binding_actions.set_pipeline_binding_active)(
        project=project, user=user, request=None, binding=binding, active=True)

    binding.refresh_from_db()
    assert binding.active is True


def test_enabling_a_binding_on_an_archived_project_is_blocked(project, user, binding):
    archive(project, user)
    with pytest.raises(ProjectArchived):
        async_to_sync(binding_actions.set_pipeline_binding_active)(
            project=project, user=user, request=None, binding=binding, active=True)


def test_deactivator_registry_is_extensible(project, user, monkeypatch):
    seen = []
    monkeypatch.setattr(
        project_deactivators, "PROJECT_DEACTIVATORS", [*project_deactivators.PROJECT_DEACTIVATORS, seen.append])

    archive(project, user)

    assert seen == [project]


def test_a_failing_deactivator_rolls_the_archive_back(project, user, binding, monkeypatch):
    def boom(_project):
        raise RuntimeError("nope")

    monkeypatch.setattr(
        project_deactivators, "PROJECT_DEACTIVATORS", [*project_deactivators.PROJECT_DEACTIVATORS, boom])

    with pytest.raises(RuntimeError):
        archive(project, user)

    binding.refresh_from_db()
    assert binding.active is True
    assert is_project_archived_sync(project) is False


# --- polling skips inactive bindings ----------------------------------------------------------------------------

def test_fan_out_etl_polls_skips_inactive_bindings(binding, monkeypatch):
    enqueued = []
    monkeypatch.setattr(tasks, "poll_pipeline_binding", type("T", (), {"enqueue": lambda s, a: enqueued.append(a)})())
    PipelineBinding.objects.filter(pk=binding.pk).update(active=False)

    result = tasks.fan_out_etl_polls.func()

    assert enqueued == []
    assert result == {"bindings_polled": 0}


def test_poll_binding_skips_an_inactive_binding(binding):
    binding.active = False
    binding.save()
    assert polling.poll_binding(binding) is None


def test_poll_binding_skips_a_binding_of_an_archived_project(project, user, binding):
    """Guard even if the flag was flipped back by hand."""
    archive(project, user)
    PipelineBinding.objects.filter(pk=binding.pk).update(active=True)
    binding.refresh_from_db()
    assert polling.poll_binding(binding) is None


# --- loader / runner / retry guards -----------------------------------------------------------------------------

def test_load_jsonl_refuses_an_archived_project(project, user, binding):
    job = _job(binding, ETL_JOB_STATUS_RUNNING)
    archive(project, user)
    with pytest.raises(ProjectArchived):
        load_jsonl(datatype_name="measurement", project=project, etl_job=job, jsonl_text="")


def test_a_queued_job_on_an_archived_project_fails_without_running_or_retrying(project, user, binding, monkeypatch):
    job = _job(binding)
    ProjectArchive.objects.create(project=project, archived_by=user, reason_md="r", custodian=user)
    monkeypatch.setattr(runner, "get_sandbox_backend", lambda: pytest.fail("sandbox must not start"))

    result = runner.run_job(str(job.id))

    assert result.status == ETL_JOB_STATUS_FAILED
    assert "project_archived" in result.log
    assert EtlJob.objects.filter(binding=binding).count() == 1


def test_retry_infra_failure_does_not_retry_on_an_archived_project(project, user, binding):
    job = _job(binding, ETL_JOB_STATUS_RUNNING)
    ProjectArchive.objects.create(project=project, archived_by=user, reason_md="r", custodian=user)

    assert retry.retry_infra_failure(job, reason="sandbox backend unreachable") is None

    job.refresh_from_db()
    assert job.status == ETL_JOB_STATUS_FAILED
    assert "project_archived" in job.log
    assert job.log.count("[orchestrator]") == 1
    assert EtlJob.objects.filter(binding=binding).count() == 1


@mock_aws
def test_a_running_job_finishes_its_sandbox_but_fails_at_load_with_project_archived(
        project, user, binding, monkeypatch):
    EtlLocationGrant.objects.create(project=project, bucket="incoming", prefix="")
    participant = StudyParticipant.objects.create(alias1="P1", research_project=project)
    concept = Concept.objects.create(
        concept_name="Body weight", vocabulary_id="LOINC", concept_class_id="Clinical Observation",
        concept_code="29463-7", valid_start_date=date(2000, 1, 1), valid_end_date=date(2099, 12, 31))
    client = boto3.client("s3", region_name="us-east-1")
    client.create_bucket(Bucket="incoming")
    client.put_object(Bucket="incoming", Key="redcap/a.csv", Body=b"raw")
    job = _job(binding)
    row = json.dumps({
        "alias1": participant.alias1, "measurement_concept_id": str(concept.concept_id),
        "measurement_type_concept_id": str(concept.concept_id), "measurement_date": "2026-01-15",
        "measurement_source_value": "W", "value_as_number": 71.5})
    result = SandboxRunResult(
        exit_code=contract.EXIT_SUCCESS, result_jsonl=f'{json.dumps({"datatype": "measurement"})}\n{row}\n'.encode(),
        log=b"ok", killed=False)

    class ArchivingBackend:
        def run(self, spec):  # the project is archived while the sandbox runs
            ProjectArchive.objects.create(project=project, archived_by=user, reason_md="r", custodian=user)
            return result

    monkeypatch.setattr(runner, "get_sandbox_backend", lambda: ArchivingBackend())
    finished = runner.run_job(str(job.id))

    assert finished.status == ETL_JOB_STATUS_FAILED
    assert "project_archived" in finished.log
    assert Measurement.objects.count() == 0
    assert EtlJob.objects.filter(binding=binding).count() == 1
