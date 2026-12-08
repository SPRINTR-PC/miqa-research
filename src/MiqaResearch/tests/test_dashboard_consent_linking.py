"""Project Settings > Consent linking section (#461, spec #449) and the linked version on the consent table.
Driven through the real views."""
from datetime import UTC, date, datetime

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from MiqaResearch.actions.project_documents import add_document_version, create_project_document
from MiqaResearch.data.models import (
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

User = get_user_model()
run = async_to_sync
HTMX = {"HTTP_HX_REQUEST": "true"}
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _env(settings, tmp_path):
    settings.FERNET_KEY = b"EiGdHopiKZdBZwVCP4dVJitPrrDnOuGAd94W4EZpwQc="
    settings.SENSITIVE_DATA_HASH_KEY = "H2QCB14temR-C2JnLORSE5TxPwLd8iy3YygNPQ-corA="
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Linking Project", description="d")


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


@pytest.fixture
def version(project, pi):
    document = run(create_project_document)(
        project=project, user=pi.user, request=None, kind="participant_information", label="Sheet EN")
    return run(add_document_version)(
        document=document, user=pi.user, request=None, valid_from=date(2026, 2, 1), body_md="text")


_n = iter(range(10_000))


def _consent(project, label, signed=datetime(2026, 3, 1, tzinfo=UTC)):
    n = next(_n)
    participant = StudyParticipant.objects.create(
        research_project=project, person_source_value=f"19121212{n:04d}", alias1=f"A{n}")
    consent_type, _ = ParticipantConsentType.objects.get_or_create(label="Blood", research_project=project)
    clinic, _ = Clinic.objects.get_or_create(clinic_code="K-01", defaults={"clinic_name": "K"})
    return ParticipantConsent.objects.create(
        study_participant=participant, consent_type=consent_type, consent_signed_date=signed, clinic=clinic,
        participant_information_version=label)


def _section_url(project):
    return reverse("dashboard_tab_project_settings_content", args=[project.id]) + "?section=consent"


def _set_url(project):
    return reverse("dashboard_tab_project_settings_consent_mapping", args=[project.id])


def test_section_lists_labels_with_counts_and_flags_unmapped(project, pi, version):
    _consent(project, "v2")
    _consent(project, "v2")
    _consent(project, "v3")

    body = pi.get(_section_url(project), **HTMX).content.decode()

    assert "v2" in body and "v3" in body
    assert "Unmapped" in body
    assert "Sheet EN" in body  # picker option


def test_pi_maps_a_label_and_consents_are_linked(project, pi, version):
    consent = _consent(project, "v2")

    response = pi.post(_set_url(project), {"label": "v2", "version": str(version.id)}, **HTMX)

    assert response.status_code == 200
    consent.refresh_from_db()
    assert consent.participant_information_document_version == version
    assert "[Unmapped]" not in response.content.decode()


def test_empty_version_removes_the_mapping(project, pi, version):
    consent = _consent(project, "v2")
    pi.post(_set_url(project), {"label": "v2", "version": str(version.id)}, **HTMX)

    pi.post(_set_url(project), {"label": "v2", "version": ""}, **HTMX)

    consent.refresh_from_db()
    assert consent.participant_information_document_version is None
    assert ParticipantInformationMapping.objects.count() == 0


def test_date_mismatch_is_a_warning_not_a_block(project, pi, version):
    consent = _consent(project, "old", signed=datetime(2025, 1, 1, tzinfo=UTC))  # before valid-from 2026-02-01

    response = pi.post(_set_url(project), {"label": "old", "version": str(version.id)}, **HTMX)

    consent.refresh_from_db()
    assert consent.participant_information_document_version == version
    assert "signed outside the version" in response.content.decode()


def test_version_of_another_project_is_rejected(project, pi, version):
    other = ResearchProject.objects.create(name="Other", description="")
    admin = User.objects.create_superuser(username="root", password="pw")
    document = run(create_project_document)(
        project=other, user=admin, request=None, kind="participant_information", label="Foreign")
    foreign = run(add_document_version)(
        document=document, user=admin, request=None, valid_from=date(2026, 1, 1), body_md="x")
    _consent(project, "v2")

    response = pi.post(_set_url(project), {"label": "v2", "version": str(foreign.id)}, **HTMX)

    assert ParticipantInformationMapping.objects.count() == 0
    assert response.status_code == 200
    assert "Select a valid choice" in response.content.decode()


def test_archived_project_shows_disabled_controls_with_note_and_refuses_changes(project, pi, version):
    _consent(project, "v2")
    ProjectArchive.objects.create(project=project, archived_by=pi.user, reason_md="r", custodian=pi.user)

    body = pi.get(_section_url(project), **HTMX).content.decode()
    assert "read-only" in body
    assert "disabled" in body

    response = pi.post(_set_url(project), {"label": "v2", "version": str(version.id)}, **HTMX)
    assert ParticipantInformationMapping.objects.count() == 0
    assert "archived" in response.content.decode()


def test_custodian_only_user_gets_404_on_section_and_post(project, pi, version):
    custodian = _client(project, None)
    ProjectArchive.objects.create(project=project, archived_by=pi.user, reason_md="r", custodian=custodian.user)

    assert custodian.get(_section_url(project), **HTMX).status_code == 404
    assert custodian.post(_set_url(project), {"label": "v2", "version": str(version.id)}, **HTMX).status_code == 404


def test_ordinary_member_gets_404(project, version):
    member = _client(project, "Annotator")

    assert member.get(_section_url(project), **HTMX).status_code == 404
    assert member.post(_set_url(project), {"label": "v2", "version": str(version.id)}, **HTMX).status_code == 404


def test_consent_table_shows_the_linked_version_label_number_and_valid_from(project, pi, version):
    _consent(project, "v2")
    pi.post(_set_url(project), {"label": "v2", "version": str(version.id)}, **HTMX)

    url = reverse("api-v1:dashboard_consent_statistics_table", kwargs={"project_id": project.id})
    row = pi.get(url).json()["rows"][0]

    assert row["participant_information_document_version__document__label"] == "Sheet EN"
    assert row["participant_information_document_version__number"] == 1
    assert str(row["participant_information_document_version__valid_from"]).startswith("2026-02-01")
