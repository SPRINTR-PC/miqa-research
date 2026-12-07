"""Participant Information Mapping (#460, spec #449): per-project source label -> Document Version, and the derived
`ParticipantConsent.participant_information_document_version` link."""
from datetime import UTC, date, datetime

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.db.models import ProtectedError

from contract.constants.audit_log import (
    EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_CHANGED,
    EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_REMOVED,
)
from contract.constants.research_project_role import PROJECT_ROLE_ADMIN, PROJECT_ROLE_ANNOTATOR, PROJECT_ROLE_PI
from MiqaResearch.actions.participant_information_mapping import (
    ParticipantInformationMappingInvalid,
    ParticipantInformationMappingPermissionDenied,
    recompute_consent_links,
    remove_participant_information_mapping,
    set_participant_information_mapping,
)
from MiqaResearch.actions.project_documents import (
    add_document_version,
    create_project_document,
    deprecate_document_version,
    hard_delete_document_version,
)
from MiqaResearch.actions.project_guard import ProjectArchived
from MiqaResearch.data.models import (
    AuditLog,
    Clinic,
    ParticipantConsent,
    ParticipantConsentType,
    ParticipantInformationMapping,
    ProjectArchive,
    ResearchProject,
    ResearchProjectRole,
    ResearchProjectUserRoleMap,
    StudyParticipant,
)
from MiqaResearch.readers.participant_information_mapping import list_source_labels
from MiqaResearch.tasks.consent.recompute_consent_links import recompute_project_consent_links

User = get_user_model()
run = async_to_sync


@pytest.fixture(autouse=True)
def _keys(settings, tmp_path):
    settings.FERNET_KEY = b"EiGdHopiKZdBZwVCP4dVJitPrrDnOuGAd94W4EZpwQc="
    settings.SENSITIVE_DATA_HASH_KEY = "H2QCB14temR-C2JnLORSE5TxPwLd8iy3YygNPQ-corA="
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Map project", description="")


def _member(project, role_name):
    user = User.objects.create_user(username=f"u-{project.name}-{role_name.lower().replace(' ', '')}", password="pw")
    role, _ = ResearchProjectRole.objects.get_or_create(name=role_name, defaults={"description": role_name})
    ResearchProjectUserRoleMap.objects.create(user=user, project=project, role=role)
    return user


@pytest.fixture
def pi(project):
    return _member(project, PROJECT_ROLE_PI)


def _version(project, user, *, kind="participant_information", valid_from=date(2026, 1, 1), label="PIS"):
    document = run(create_project_document)(project=project, user=user, request=None, kind=kind, label=label)
    return run(add_document_version)(
        document=document, user=user, request=None, valid_from=valid_from, body_md="text")


@pytest.fixture
def v1(project, pi):
    return _version(project, pi)


_counter = iter(range(10_000))


def _consent(project, label, signed=datetime(2026, 3, 1, tzinfo=UTC)):
    n = next(_counter)
    participant = StudyParticipant.objects.create(
        research_project=project, person_source_value=f"19121212{n:04d}", alias1=f"A{n}")
    consent_type, _ = ParticipantConsentType.objects.get_or_create(label="Blood", research_project=project)
    clinic, _ = Clinic.objects.get_or_create(clinic_code="K-01", defaults={"clinic_name": "K"})
    return ParticipantConsent.objects.create(
        study_participant=participant, consent_type=consent_type, consent_signed_date=signed, clinic=clinic,
        participant_information_version=label)


def _map(project, user, label, version):
    return run(set_participant_information_mapping)(
        project=project, user=user, request=None, source_label=label, document_version=version)


def _unmap(mapping, user):
    return run(remove_participant_information_mapping)(mapping=mapping, user=user, request=None)


def _linked(consent):
    consent.refresh_from_db()
    return consent.participant_information_document_version


# --- derived link follows the mapping ---------------------------------------------------------------------

def test_creating_a_mapping_links_existing_consents_with_that_label(project, pi, v1):
    matching, other, no_label = _consent(project, "v2"), _consent(project, "v3"), _consent(project, None)

    _map(project, pi, "v2", v1)

    assert (_linked(matching), _linked(other), _linked(no_label)) == (v1, None, None)


def test_labels_match_after_normalisation_and_the_source_string_is_untouched(project, pi, v1):
    consent = _consent(project, "  Version  2 ")

    mapping = _map(project, pi, "version 2", v1)

    assert mapping.source_label == "version 2"
    assert _linked(consent) == v1
    assert consent.participant_information_version == "  Version  2 "


def test_changing_a_mapping_relinks_and_removing_it_unlinks(project, pi, v1):
    v2 = _version(project, pi, valid_from=date(2026, 6, 1), label="PIS 2")
    consent = _consent(project, "x")
    _map(project, pi, "x", v1)

    _map(project, pi, "X", v2)
    assert (_linked(consent), ParticipantInformationMapping.objects.count()) == (v2, 1)

    _unmap(ParticipantInformationMapping.objects.get(), pi)
    assert (_linked(consent), ParticipantInformationMapping.objects.count()) == (None, 0)


def test_a_mapping_applies_only_within_its_own_project(project, pi, v1):
    other_project = ResearchProject.objects.create(name="Other", description="")
    foreign = _consent(other_project, "v2")

    _map(project, pi, "v2", v1)

    assert _linked(foreign) is None


def test_deprecated_versions_can_be_mapped(project, pi, v1):
    run(deprecate_document_version)(version=v1, user=pi, request=None)
    consent = _consent(project, "v2")

    _map(project, pi, "v2", v1)

    assert _linked(consent) == v1


def test_recompute_derives_for_consents_loaded_without_a_link(project, pi, v1):
    _map(project, pi, "v2", v1)
    late = _consent(project, "v2")  # loaded after the mapping existed, link not yet derived
    assert _linked(late) is None

    changed = recompute_consent_links(project.id)

    assert (changed, _linked(late)) == (1, v1)


# --- validation and permissions --------------------------------------------------------------------------

def test_only_participant_information_versions_of_the_same_project_can_be_mapped(project, pi, v1):
    ethics = _version(project, pi, kind="ethics_approval", label="Ethics")
    other_project = ResearchProject.objects.create(name="Other", description="")
    foreign = _version(other_project, _member(other_project, PROJECT_ROLE_PI), label="Theirs")

    for bad in (ethics, foreign):
        with pytest.raises(ParticipantInformationMappingInvalid):
            _map(project, pi, "v2", bad)
    with pytest.raises(ParticipantInformationMappingInvalid):
        _map(project, pi, "   ", v1)
    assert not ParticipantInformationMapping.objects.exists()


def test_pi_admin_staff_and_superusers_may_manage_mappings_but_members_may_not(project, v1):
    allowed = [_member(project, PROJECT_ROLE_ADMIN), User.objects.create_user(username="s", is_staff=True),
               User.objects.create_user(username="r", is_superuser=True)]
    for index, user in enumerate(allowed):
        _map(project, user, f"label {index}", v1)

    with pytest.raises(ParticipantInformationMappingPermissionDenied):
        _map(project, _member(project, PROJECT_ROLE_ANNOTATOR), "nope", v1)
    assert ParticipantInformationMapping.objects.count() == 3


def test_mapping_actions_are_frozen_while_archived(project, pi, v1):
    mapping = _map(project, pi, "v2", v1)
    ProjectArchive.objects.create(project=project, archived_by=pi, reason_md="r", custodian=pi)

    with pytest.raises(ProjectArchived):
        _map(project, pi, "v3", v1)
    with pytest.raises(ProjectArchived):
        _unmap(mapping, pi)
    assert ParticipantInformationMapping.objects.count() == 1


# --- PROTECT -----------------------------------------------------------------------------------------------

def test_a_linked_version_cannot_be_deleted_directly(project, pi, v1):
    _consent(project, "v2")
    _map(project, pi, "v2", v1)

    with pytest.raises(ProtectedError):
        v1.hard_delete()


def test_superuser_hard_delete_removes_mappings_and_unlinks_consents_first(project, pi, v1):
    consent = _consent(project, "v2")
    _map(project, pi, "v2", v1)
    root = User.objects.create_user(username="root", is_superuser=True)

    run(hard_delete_document_version)(user=root, version=v1)

    assert (_linked(consent), ParticipantInformationMapping.objects.count()) == (None, 0)


# --- audit ---------------------------------------------------------------------------------------------------

def test_changes_are_audited_with_counts(project, pi, v1):
    _consent(project, "v2")
    _consent(project, "v2")
    mapping = _map(project, pi, "v2", v1)
    _unmap(mapping, pi)

    changed = AuditLog.objects.get(event_type=EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_CHANGED, project=project)
    removed = AuditLog.objects.get(event_type=EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_REMOVED, project=project)
    assert changed.metadata["consents_updated"] == 2
    assert removed.metadata["consents_updated"] == 2


# --- bulk at the scale boundary --------------------------------------------------------------------------------

def test_at_the_threshold_recompute_is_inline(project, pi, v1, settings):
    settings.PARTICIPANT_INFORMATION_BULK_RECOMPUTE_THRESHOLD = 2
    consents = [_consent(project, "v2") for _ in range(2)]

    _map(project, pi, "v2", v1)

    assert [_linked(c) for c in consents] == [v1, v1]
    assert AuditLog.objects.get(project=project, event_type=EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_CHANGED).metadata["queued"] is False


def test_above_the_threshold_recompute_is_a_background_job(project, pi, v1, settings):
    settings.PARTICIPANT_INFORMATION_BULK_RECOMPUTE_THRESHOLD = 2
    consents = [_consent(project, "v2") for _ in range(3)]

    _map(project, pi, "v2", v1)

    assert [_linked(c) for c in consents] == [None, None, None]
    assert AuditLog.objects.get(project=project, event_type=EVENT_TYPE_PARTICIPANT_INFORMATION_MAPPING_CHANGED).metadata["queued"] is True

    recompute_project_consent_links.func(str(project.id))  # what the worker runs

    assert [_linked(c) for c in consents] == [v1, v1, v1]


# --- reader --------------------------------------------------------------------------------------------------

def test_source_labels_list_counts_unmapped_flags_and_date_mismatches(project, pi, v1):
    _consent(project, "v2", signed=datetime(2025, 12, 31, tzinfo=UTC))  # before valid_from 2026-01-01
    _consent(project, "V2 ", signed=datetime(2099, 1, 1, tzinfo=UTC))  # after the deprecation below
    _consent(project, "v2", signed=datetime(2026, 3, 1, tzinfo=UTC))  # fine
    _consent(project, "old")
    _consent(project, None)
    _map(project, pi, "v2", v1)
    run(deprecate_document_version)(version=v1, user=pi, request=None)

    rows = {row.label: row for row in run(list_source_labels)(project)}

    assert set(rows) == {"v2", "old"}
    assert (rows["v2"].consent_count, rows["v2"].mapped_version, rows["v2"].unmapped,
            rows["v2"].date_mismatch_count) == (3, v1, False, 2)
    assert (rows["old"].consent_count, rows["old"].mapped_version, rows["old"].unmapped,
            rows["old"].date_mismatch_count) == (1, None, True, 0)


def test_a_mapping_without_consents_is_still_listed(project, pi, v1):
    _map(project, pi, "unused", v1)

    rows = run(list_source_labels)(project)

    assert [(row.label, row.consent_count, row.unmapped) for row in rows] == [("unused", 0, False)]


# --- ETL load derives the link -------------------------------------------------------------------------------

def test_etl_consent_load_derives_the_link(project, pi, v1):
    from MiqaResearch.etl_datatypes.participant_consent import load_participant_consent_rows
    from mires_etl.schemas.participant_consent import ParticipantConsentRowSchema
    _map(project, pi, "v2", v1)
    base = {
        "person_source_value": "191212121212", "name": "T", "consent_type": "Blood",
        "consent_signed_date": "2026-03-01T10:00:00+01:00", "status": "Signerad", "clinic_code": "K-01",
        "source": "S"}

    load_participant_consent_rows(
        project=project, etl_job=None, rows=[ParticipantConsentRowSchema(**base, participant_information_version="v2")])
    consent = ParticipantConsent.objects.get()
    assert _linked(consent) == v1

    load_participant_consent_rows(
        project=project, etl_job=None, rows=[ParticipantConsentRowSchema(**base, participant_information_version="v9")])
    assert _linked(consent) is None
