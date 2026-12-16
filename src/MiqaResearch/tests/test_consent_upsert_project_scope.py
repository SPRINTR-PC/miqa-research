from datetime import UTC, datetime

import pytest
from asgiref.sync import async_to_sync
from django.test import override_settings

from MiqaResearch.actions.consents.participant_consents import create_participant_consents
from MiqaResearch.data.models import ParticipantConsent, ParticipantConsentType, ResearchProject, StudyParticipant
from MiqaResearch.data.serializers.participant_consent import UploadConsentSchema


def _payload(participant_study_id, label):
    return UploadConsentSchema(
        participant_study_id=participant_study_id, status="signed", signed_date=datetime(2026, 1, 1, tzinfo=UTC),
        last_updated=datetime(2026, 1, 1, tzinfo=UTC), retracted=None, clinic="C1", comment="",
        consent_labels=[label], participant_information_version=None, source=None)


@pytest.mark.django_db(transaction=True)
def test_consent_upsert_uses_the_consent_project_type_when_another_project_has_the_same_label():
    consent_project = ResearchProject.objects.create(name="Consents")
    other = ResearchProject.objects.create(name="Other")
    ParticipantConsentType.objects.create(label="Blood samples", research_project=other)
    wanted = ParticipantConsentType.objects.create(label="Blood samples", research_project=consent_project)
    participant = StudyParticipant.objects.create(alias1="P1", research_project=consent_project)

    with override_settings(TASK_CONSENT_RESEARCH_PROJECT_NAME="Consents"):
        created, _ = async_to_sync(create_participant_consents)([_payload(str(participant.id), "Blood samples")])

    assert created == 1
    assert ParticipantConsent.objects.get().consent_type == wanted


@pytest.mark.django_db(transaction=True)
def test_consent_upsert_creates_the_type_in_the_consent_project_when_only_another_project_has_the_label():
    consent_project = ResearchProject.objects.create(name="Consents")
    other = ResearchProject.objects.create(name="Other")
    ParticipantConsentType.objects.create(label="Blood samples", research_project=other)
    participant = StudyParticipant.objects.create(alias1="P1", research_project=consent_project)

    with override_settings(TASK_CONSENT_RESEARCH_PROJECT_NAME="Consents"):
        async_to_sync(create_participant_consents)([_payload(str(participant.id), "Blood samples")])

    assert ParticipantConsent.objects.get().consent_type.research_project == consent_project
