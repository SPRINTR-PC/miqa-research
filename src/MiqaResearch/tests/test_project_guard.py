"""Archived Project freeze (#452, spec #449, ADR 0037): every guarded action rejects on an archived project and
works after unarchive; the exempt paths keep working; a contract test classifies every public action function."""
import ast
import importlib
import inspect
import pkgutil
from datetime import date

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from contract.constants.audit_log import EVENT_TYPE_API_CLIENT_REVOKED
from contract.constants.etl import ETL_JOB_STATUS_FAILED, ETL_SCRIPT_ORIGIN_NATIVE
from MiqaResearch import actions as actions_package
from MiqaResearch.actions import blinding, client_bindings, participant_key_admin
from MiqaResearch.actions.annotations import retire_object, save_viewer_object
from MiqaResearch.actions.etl import bindings, jobs, scripts, sources
from MiqaResearch.actions.etl import settings as etl_settings
from MiqaResearch.actions.project_archive import unarchive_project
from MiqaResearch.actions.project_documents import create_project_document
from MiqaResearch.actions.project_guard import (
    ProjectArchived,
    require_project_writable,
    require_project_writable_sync,
)
from MiqaResearch.actions.project_settings import update_project_general
from MiqaResearch.data.models import (
    AuditLog,
    EtlJob,
    EtlLocationGrant,
    EtlScript,
    EtlScriptVersion,
    EtlSourceLocation,
    ParticipantKey,
    PipelineBinding,
    ProjectArchive,
    ResearchProject,
    StudyParticipant,
)
from MiqaResearch.interfaces.http.api.views.viewer.errors import http_error
from MiqaResearch.interfaces.http.views.dashboard.etl import _attempt
from MiqaResearch.readers.project_archive import is_project_writable
from tests.dicom_fixtures import build_ct_image
from tests.test_annotations_api import _ingest, _sr_for, _upload

User = get_user_model()


@pytest.fixture(autouse=True)
def _settings(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.FERNET_KEY = b"EiGdHopiKZdBZwVCP4dVJitPrrDnOuGAd94W4EZpwQc="
    settings.SENSITIVE_DATA_HASH_KEY = "H2QCB14temR-C2JnLORSE5TxPwLd8iy3YygNPQ-corA="


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Frozen", description="d")


@pytest.fixture
def user(db):
    """A superuser: sees every participant and passes every role check, so only the guard can refuse."""
    return User.objects.create_user(username="actor", password="pw", is_superuser=True)


def archive(project, user):
    return ProjectArchive.objects.create(project=project, archived_by=user, reason_md="r", custodian=user)


def unarchive(project, user):
    async_to_sync(unarchive_project)(project=project, unarchived_by=user, reason_md="oops")


def run(action, **kwargs):
    return async_to_sync(action)(**kwargs)


# --- the guard itself ------------------------------------------------------------------------------------------

def test_guard_passes_on_an_active_project_and_raises_on_an_archived_one(project, user):
    run(require_project_writable, project=project)
    require_project_writable_sync(project)
    assert async_to_sync(is_project_writable)(project) is True

    archive(project, user)

    with pytest.raises(ProjectArchived):
        run(require_project_writable, project=project)
    with pytest.raises(ProjectArchived):
        require_project_writable_sync(project)
    assert async_to_sync(is_project_writable)(project) is False


def test_the_guard_follows_unarchive(project, user):
    archive(project, user)
    unarchive(project, user)

    run(require_project_writable, project=project)


# --- guarded actions: reject while archived, work after unarchive ----------------------------------------------
# Each case builds its fixtures first (so a failure is the guard's, not a missing row) and returns the attempt.

def _source(name="s.py"):
    return SimpleUploadedFile(name, b"print()")


def _native_version():
    script = EtlScript.objects.create(name="Native", origin=ETL_SCRIPT_ORIGIN_NATIVE, project=None)
    return EtlScriptVersion.objects.create(script=script, version=1, source=_source(), sha256="0" * 64)


def _custom_script(project, user):
    return run(
        scripts.create_custom_script, project=project, user=user, request=None, name="n", description="d",
        datatype_name="", source=_source())


def _grant_and_location(project):
    grant = EtlLocationGrant.objects.create(project=project, bucket="incoming", prefix="redcap/")
    location = EtlSourceLocation.objects.create(project=project, name="Loc", bucket="incoming", prefix="redcap/a/")
    return grant, location


def _binding(project):
    _, location = _grant_and_location(project)
    return PipelineBinding.objects.create(
        project=project, source_bucket="incoming", source_prefix="redcap/a/", script_version=_native_version(),
        raw_bucket="raw", raw_prefix="", raw_retention="move", source_location=location)


def _issue(project, user):
    return run(client_bindings.issue_client, project=project, user=user, request=None, name="c")


def _keyed_participant(project, tmp_path):
    ct = _ingest(project, tmp_path, build_ct_image(), "ct.dcm")
    return ct, ct.series.study.participant_key, StudyParticipant.objects.create(alias1="P-1", research_project=project)


def _saved_object(project, user, tmp_path):
    ct = _ingest(project, tmp_path, build_ct_image(), "ct.dcm")
    raw = _upload(_sr_for(ct)).read()
    return ct, raw


def _case_create_custom_script(project, user, tmp_path):
    return lambda: _custom_script(project, user)


def _case_customize_native(project, user, tmp_path):
    native = _native_version().script
    return lambda: run(scripts.customize_native_script, project=project, user=user, request=None, native_script=native)


def _case_update_custom_script(project, user, tmp_path):
    script = _custom_script(project, user)
    return lambda: run(
        scripts.update_custom_script, project=project, user=user, request=None, script=script, name="x",
        description="y")


def _case_create_script_version(project, user, tmp_path):
    script = _custom_script(project, user)
    return lambda: run(
        scripts.create_script_version, project=project, user=user, request=None, script=script, source=_source())


def _case_archive_custom_script(project, user, tmp_path):
    script = _custom_script(project, user)
    return lambda: run(scripts.archive_custom_script, project=project, user=user, request=None, script=script)


def _case_create_binding(project, user, tmp_path):
    _, location = _grant_and_location(project)
    version = _native_version()
    return lambda: run(
        bindings.create_pipeline_binding, project=project, user=user, request=None, source_location=location,
        script_version_id=version.id, raw_bucket="raw", raw_prefix="")


def _case_update_binding(project, user, tmp_path):
    binding = _binding(project)
    return lambda: run(
        bindings.update_pipeline_binding, project=project, user=user, request=None, binding=binding,
        script_version_id=binding.script_version_id, raw_bucket="raw", raw_prefix="",
        grouping_mode=binding.grouping_mode, raw_retention="move")


def _case_set_binding_active(project, user, tmp_path):
    binding = _binding(project)
    return lambda: run(
        bindings.set_pipeline_binding_active, project=project, user=user, request=None, binding=binding, active=True)


def _case_etl_settings(project, user, tmp_path):
    return lambda: run(etl_settings.update_etl_project_settings, project=project, user=user, request=None)


def _case_retry_job(project, user, tmp_path):
    binding = _binding(project)
    job = EtlJob.objects.create(binding=binding, script_version=binding.script_version, status=ETL_JOB_STATUS_FAILED)
    return lambda: run(jobs.retry_failed_job, project=project, user=user, request=None, job=job)


def _case_create_location(project, user, tmp_path):
    EtlLocationGrant.objects.create(project=project, bucket="incoming", prefix="redcap/")
    return lambda: run(
        sources.create_source_location, project=project, user=user, request=None, name="New", bucket="incoming",
        prefix="redcap/new/")


def _case_rename_location(project, user, tmp_path):
    _, location = _grant_and_location(project)
    return lambda: run(
        sources.rename_source_location, project=project, user=user, request=None, location=location, name="Renamed")


def _case_update_location(project, user, tmp_path):
    _, location = _grant_and_location(project)
    return lambda: run(
        sources.update_source_location, project=project, user=user, request=None, location=location, name="Renamed")


def _case_delete_location(project, user, tmp_path):
    _, location = _grant_and_location(project)
    return lambda: run(sources.delete_source_location, project=project, user=user, request=None, location=location)


def _case_create_grant(project, user, tmp_path):
    return lambda: run(
        sources.create_location_grant, project=project, user=user, request=None, bucket="incoming", prefix="x/")


def _case_update_grant(project, user, tmp_path):
    grant, _ = _grant_and_location(project)
    return lambda: run(sources.update_location_grant, project=project, user=user, request=None, grant=grant, name="R")


def _case_delete_grant(project, user, tmp_path):
    grant = EtlLocationGrant.objects.create(project=project, bucket="incoming", prefix="lonely/")
    return lambda: run(sources.delete_location_grant, project=project, user=user, request=None, grant=grant)


def _case_issue_client(project, user, tmp_path):
    return lambda: _issue(project, user)


def _case_update_client(project, user, tmp_path):
    binding = _issue(project, user).binding
    return lambda: run(
        client_bindings.update_client, binding=binding, user=user, request=None, site=None, dicom_raw=True)


def _case_rotate_client(project, user, tmp_path):
    binding = _issue(project, user).binding
    return lambda: run(client_bindings.rotate_client_secret, binding=binding, user=user, request=None)


def _case_blinded_annotation(project, user, tmp_path):
    return lambda: blinding.set_blinded_annotation(user=user, project_id=project.pk, blinded=True)


def _case_save_object(project, user, tmp_path):
    ct, raw = _saved_object(project, user, tmp_path)
    return lambda: save_viewer_object(user=user, raw_bytes=raw, source_series_uids=[ct.series.series_instance_uid])


def _case_retire_object(project, user, tmp_path):
    ct, raw = _saved_object(project, user, tmp_path)
    saved = save_viewer_object(user=user, raw_bytes=raw, source_series_uids=[ct.series.series_instance_uid])
    return lambda: retire_object(user=user, object_id=saved.pk)


def _case_link_key(project, user, tmp_path):
    _, key, participant = _keyed_participant(project, tmp_path)
    ParticipantKey.objects.filter(pk=key.pk).update(study_participant=None)
    return lambda: participant_key_admin.link_key(user=user, key_id=key.pk, participant_id=participant.pk)


def _case_repoint_key(project, user, tmp_path):
    _, key, participant = _keyed_participant(project, tmp_path)
    other = StudyParticipant.objects.create(alias1="P-2", research_project=project)
    ParticipantKey.objects.filter(pk=key.pk).update(study_participant=participant)
    return lambda: participant_key_admin.repoint_key(user=user, key_id=key.pk, reason="fix", participant_id=other.pk)


def _case_unlink_key(project, user, tmp_path):
    _, key, participant = _keyed_participant(project, tmp_path)
    ParticipantKey.objects.filter(pk=key.pk).update(study_participant=participant)
    return lambda: participant_key_admin.unlink_key(user=user, key_id=key.pk, reason="fix")


def _pi_version(project, user):
    from MiqaResearch.actions.project_documents import add_document_version
    document = run(create_project_document, project=project, user=user, request=None,
                   kind="participant_information", label="PIS")
    return run(add_document_version, document=document, user=user, request=None,
               valid_from=date(2026, 1, 1), body_md="t")


def _case_set_pi_mapping(project, user, tmp_path):
    from MiqaResearch.actions import participant_information_mapping as mapping_actions
    version = _pi_version(project, user)
    return lambda: run(mapping_actions.set_participant_information_mapping, project=project, user=user,
                       request=None, source_label="v1", document_version=version)


def _case_remove_pi_mapping(project, user, tmp_path):
    from MiqaResearch.actions import participant_information_mapping as mapping_actions
    from MiqaResearch.data.models import ParticipantInformationMapping
    version = _pi_version(project, user)
    mapping = ParticipantInformationMapping.objects.create(
        project=project, source_label="v1", document_version=version, created_by=user, updated_by=user)
    return lambda: run(mapping_actions.remove_participant_information_mapping, mapping=mapping, user=user,
                       request=None)


GUARDED_CASES = {
    "participant_information_mapping.set_participant_information_mapping": _case_set_pi_mapping,
    "participant_information_mapping.remove_participant_information_mapping": _case_remove_pi_mapping,
    "scripts.create_custom_script": _case_create_custom_script,
    "scripts.customize_native_script": _case_customize_native,
    "scripts.update_custom_script": _case_update_custom_script,
    "scripts.create_script_version": _case_create_script_version,
    "scripts.archive_custom_script": _case_archive_custom_script,
    "bindings.create_pipeline_binding": _case_create_binding,
    "bindings.update_pipeline_binding": _case_update_binding,
    "bindings.set_pipeline_binding_active": _case_set_binding_active,
    "settings.update_etl_project_settings": _case_etl_settings,
    "jobs.retry_failed_job": _case_retry_job,
    "sources.create_source_location": _case_create_location,
    "sources.rename_source_location": _case_rename_location,
    "sources.update_source_location": _case_update_location,
    "sources.delete_source_location": _case_delete_location,
    "sources.create_location_grant": _case_create_grant,
    "sources.update_location_grant": _case_update_grant,
    "sources.delete_location_grant": _case_delete_grant,
    "client_bindings.issue_client": _case_issue_client,
    "client_bindings.update_client": _case_update_client,
    "client_bindings.rotate_client_secret": _case_rotate_client,
    "blinding.set_blinded_annotation": _case_blinded_annotation,
    "annotations.save_viewer_object": _case_save_object,
    "annotations.retire_object": _case_retire_object,
    "participant_key_admin.link_key": _case_link_key,
    "participant_key_admin.repoint_key": _case_repoint_key,
    "participant_key_admin.unlink_key": _case_unlink_key,
}


@pytest.mark.parametrize("name", GUARDED_CASES)
def test_a_guarded_action_rejects_on_an_archived_project_and_works_after_unarchive(name, project, user, tmp_path):
    attempt = GUARDED_CASES[name](project, user, tmp_path)
    archive(project, user)

    with pytest.raises(ProjectArchived):
        attempt()

    unarchive(project, user)
    attempt()


# --- exempt paths keep working while archived ------------------------------------------------------------------

def test_revoke_client_works_while_archived(project, user):
    binding = _issue(project, user).binding
    archive(project, user)

    run(client_bindings.revoke_client, binding=binding, user=user, request=None)

    assert AuditLog.objects.filter(event_type=EVENT_TYPE_API_CLIENT_REVOKED, project=project).exists()


def test_name_and_description_edits_work_while_archived(project, user):
    archive(project, user)

    run(update_project_general, project=project, name="Renamed", description="new")

    project.refresh_from_db()
    assert (project.name, project.description) == ("Renamed", "new")


def test_project_document_actions_work_while_archived(project, user):
    archive(project, user)

    document = run(
        create_project_document, project=project, user=user, request=None, kind="custom", label="L", description="")

    assert document.project_id == project.pk


def test_audit_log_writes_work_while_archived(project, user):
    archive(project, user)

    AuditLog.objects.record("project_unarchived", user=user, project=project, metadata={})

    assert AuditLog.objects.filter(project=project, event_type="project_unarchived").exists()


def test_the_unbound_consent_upsert_client_still_records_consents_while_archived(project, user):
    from MiqaResearch.actions.consents.participant_consents import create_participant_consents
    from MiqaResearch.data.models import ParticipantConsentType
    ParticipantConsentType.objects.create(label="Participation", research_project=project)
    archive(project, user)

    assert run(create_participant_consents, new_consents=[]) == (0, 0)


def test_blinding_reveal_and_key_table_reads_are_not_guarded():
    for module, function in ((blinding, "reveal_participant"), (participant_key_admin, "open_key_table")):
        assert not _calls_guard(_public_functions(module)[function])


# --- failure UX per layer -----------------------------------------------------------------------------------------

def test_the_viewer_api_answers_409_for_an_archived_project():
    error = http_error(ProjectArchived())

    assert error.status_code == 409
    assert "archived" in str(error.message)


def test_an_etl_dashboard_action_on_an_archived_project_becomes_a_form_error(project, user):
    archive(project, user)

    message = async_to_sync(_attempt)(
        etl_settings.update_etl_project_settings(project=project, user=user, request=None))

    assert "archived" in message


def _dashboard_client(user, project):
    from django.test import Client

    from MiqaResearch.data.models import ResearchProjectRole, ResearchProjectUserRoleMap
    role, _ = ResearchProjectRole.objects.get_or_create(name="Admin", defaults={"description": "Admin"})
    ResearchProjectUserRoleMap.objects.get_or_create(user=user, project=project, role=role)
    client = Client()
    client.force_login(user)
    return client


HTMX = {"HTTP_HX_REQUEST": "true"}


def test_the_api_clients_panel_disables_its_controls_but_not_revoke_while_archived(project, user):
    from django.urls import reverse
    binding = _issue(project, user).binding
    archive(project, user)

    body = _dashboard_client(user, project).get(
        reverse("dashboard_tab_api_clients", args=[project.id]), **HTMX).content.decode()

    assert body.count("<button disabled ") == 3  # Issue client, Save, Rotate secret
    assert '<button class="btn btn-danger" type="submit">' in body  # Revoke stays enabled
    assert str(binding.pk) in body


def test_an_archived_dashboard_form_post_shows_the_archived_message(project, user):
    from django.urls import reverse
    archive(project, user)

    response = _dashboard_client(user, project).post(
        reverse("dashboard_tab_etl_defaults_update", args=[project.id]),
        {"log_retention_days": "", "max_script_source_bytes": ""}, **HTMX)

    assert response.status_code == 200
    assert "This project is archived and read-only." in response.content.decode()


def test_the_viewer_api_answers_409_when_blinding_is_changed_on_an_archived_project(project, user):
    archive(project, user)
    client = _dashboard_client(user, project)

    response = client.put(
        f"/api/v1/viewer/projects/{project.pk}/blinded-annotation", {"blinded": True}, content_type="application/json")

    assert response.status_code == 409


# --- contract: no project-scoped action may forget the guard ----------------------------------------------------

GUARD_NAMES = {"require_project_writable", "require_project_writable_sync"}

# module (relative to MiqaResearch.actions) -> {function: why it is exempt}. Anything public and not listed must call
# the guard. A new project-scoped action fails the contract test until it is guarded or listed here with a reason.
EXEMPT = {
    "accounts.eid": {"authenticate_with_eid": "login, not project data"},
    "blinding": {
        "reveal_participant": "session-only reading aid, audited",
        "remember_reveal": "session helper",
    },
    "client_bindings": {"revoke_client": "must be able to cut access on a frozen project"},
    "consents.participant_consents": {
        "create_participant_consents": "the unbound consent-upsert client keeps recording revocations (ADR 0037)"},
    "dicom_ingest.derived_provenance": {"record_ingested_provenance": "ETL loader path, load_jsonl guard (#453)"},
    "dicom_ingest.frame_index": {"build_frame_index": "ETL loader / maintenance", "frame_bytes": "read"},
    "dicom_ingest.load": {"load_dicom_instances": "ETL loader path, load_jsonl guard (#453)"},
    "dicom_ingest.local": {
        name: "dev/CLI ingest, goes through load_jsonl" for name in (
            "run_native_script", "create_missing_participants", "create_local_job", "ingest_local_folder")},
    "dicom_ingest.metadata_dump": {"build_metadata_dump": "pure", "payload_metadata": "pure"},
    "dicom_ingest.orphan_sweep": {"sweep_orphans": "maintenance; only deletes blobs without a row"},
    "dicom_ingest.pseudonymize": {"pseudonymize_model": "ETL loader path"},
    "dicom_ingest.records": {
        name: "ETL loader path, load_jsonl guard (#453)" for name in (
            "build_hierarchy", "add_file_size_to_series", "set_series_file_size", "set_series_frame_of_reference",
            "fill_study_series_blanks", "update_file_in_place")},
    "dicom_ingest.storage": {
        name: "ETL loader / storage helper" for name in (
            "sha256_of_stream", "store_file_bytes", "replace_file_bytes", "discard_file", "verify_stored_bytes")},
    "etl._hashing": {"sha256_of_upload": "pure"},
    "participant_information_mapping": {
        "recompute_consent_links": "derived link, recomputed at every ETL load and by the bulk job (#460)"},
    "etl.audit": {"record_etl_event": "AuditLog writes are never frozen"},
    "etl.native_scripts": {"sync_native_etl_scripts": "platform maintenance"},
    "etl.scripts": {"delete_archived_script": "deletion action, superuser only (ADR 0037)"},
    "etl.storages": {"sync_etl_storages": "platform maintenance", "browse_storage": "read; writes AuditLog only"},
    "image_access_audit": {
        name: "AuditLog writes are never frozen" for name in (
            "audit_client_access", "audit_viewer_series_open", "audit_viewer_open")},
    "participant_demographics": {
        "fill_demographics": "ETL loader helper (#453)", "fill_and_compare_demographics": "ETL loader helper (#453)"},
    "participant_key_admin": {"tracking_project": "read", "open_key_table": "read; reveal is audited"},
    "participant_keys": {
        name: "ETL loader path, load_jsonl guard (#453)" for name in (
            "link_study_keys", "ensure_linked_key", "link_keys_from_mapping", "fill_mapped_demographics")},
    "project_data_deletion": {
        "request_project_data_deletion": "deletion action, Custodian or Superuser on an archived project (ADR 0038)",
        "run_project_data_deletion": "deletion run: deletes the frozen project's data (ADR 0038)"},
    "project_archive": {
        "archive_project": "archive action", "unarchive_project": "unarchive action",
        "update_archive_settings": "Custodian, date and monitor flag stay editable while archived (ADR 0037)"},
    "project_deactivators": {
        "deactivate_etl_bindings": "runs inside the archive action", "run_project_deactivators": "archive action"},
    "project_documents": {
        name: "Project Document actions are records-keeping" for name in (
            "create_project_document", "add_document_version", "deprecate_document_version",
            "update_document_details", "update_version_change_note", "set_document_visibility",
            "hard_delete_project_document", "hard_delete_document_version")},
    "project_guard": {"require_project_writable": "the guard", "require_project_writable_sync": "the guard"},
    "project_settings": {"update_project_general": "name and description stay editable (ADR 0037)"},
    "study_participants.upsert_study_participants": {"upsert_study_participants": "ETL loader path (#453)"},
}


def _action_modules():
    for info in pkgutil.walk_packages(actions_package.__path__, prefix="MiqaResearch.actions."):
        if not info.ispkg:
            yield info.name.removeprefix("MiqaResearch.actions."), importlib.import_module(info.name)


def _public_functions(module):
    tree = ast.parse(inspect.getsource(module))
    return {
        node.name: node for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith("_")}


def _calls_guard(node) -> bool:
    return any(
        isinstance(child, ast.Call) and (
            getattr(child.func, "id", None) in GUARD_NAMES or getattr(child.func, "attr", None) in GUARD_NAMES)
        for child in ast.walk(node))


def test_every_public_action_function_is_guarded_or_exempt_with_a_reason():
    unclassified, stale, wrongly_exempt, seen = [], [], [], set()
    for module_name, module in _action_modules():
        seen.add(module_name)
        exempt = EXEMPT.get(module_name, {})
        functions = _public_functions(module)
        for name, node in functions.items():
            if name in exempt:
                if _calls_guard(node) and module_name != "project_guard":
                    wrongly_exempt.append(f"{module_name}.{name}")
            elif not _calls_guard(node):
                unclassified.append(f"{module_name}.{name}")
        stale += [f"{module_name}.{name}" for name in exempt if name not in functions]
    stale += [f"{name} (module gone)" for name in EXEMPT if name not in seen]

    assert not unclassified, f"call require_project_writable first, or add to EXEMPT with a reason: {unclassified}"
    assert not stale, f"stale EXEMPT entries: {stale}"
    assert not wrongly_exempt, f"guarded but listed as exempt: {wrongly_exempt}"


def test_every_guarded_function_has_a_behaviour_case():
    guarded = {
        f"{module_name.rsplit('.', 1)[-1]}.{name}"
        for module_name, module in _action_modules() if module_name != "project_guard"
        for name, node in _public_functions(module).items() if _calls_guard(node)}

    assert guarded == set(GUARDED_CASES)
