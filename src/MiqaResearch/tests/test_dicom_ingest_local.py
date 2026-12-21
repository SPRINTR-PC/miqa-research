"""`create_missing_participants` (dev/test helper in actions/dicom_ingest/local.py): a file's PatientID or
PatientName too long for its encrypted column must not abort the transaction with a DataError
(found by test_dicom_security's byte-mutation fuzz)."""
import pytest

from MiqaResearch.actions.dicom_ingest.local import create_missing_participants
from MiqaResearch.data.models import ResearchProject, StudyParticipant
from tests.dicom_fixtures import build_ct_image

TOO_LONG = "X" * 400  # encrypts to more than the 500-character column


@pytest.fixture(autouse=True)
def encryption_keys(settings):
    settings.FERNET_KEY = b"EiGdHopiKZdBZwVCP4dVJitPrrDnOuGAd94W4EZpwQc="
    settings.SENSITIVE_DATA_HASH_KEY = "H2QCB14temR-C2JnLORSE5TxPwLd8iy3YygNPQ-corA="


@pytest.fixture
def project(db):
    return ResearchProject.objects.create(name="Local ingest", description="")


def _write(tmp_path, **kwargs):
    build_ct_image(**kwargs).save_as(tmp_path / "ct.dcm", enforce_file_format=True)
    return tmp_path


def test_a_patient_id_too_long_to_store_creates_no_participant(project, tmp_path):
    create_missing_participants(project, _write(tmp_path, patient_id=TOO_LONG))

    assert not StudyParticipant.objects.filter(research_project=project).exists()


def test_a_patient_name_too_long_to_store_creates_the_participant_without_a_name(project, tmp_path):
    create_missing_participants(project, _write(tmp_path, patient_id="PID1", patient_name=TOO_LONG))

    participant = StudyParticipant.objects.get(research_project=project)
    assert participant.person_source_value == "PID1"
    assert participant.name is None


def test_values_that_fit_are_stored_as_before(project, tmp_path):
    create_missing_participants(project, _write(tmp_path, patient_id="PID2", patient_name="Doe^Jane"))

    participant = StudyParticipant.objects.get(research_project=project)
    assert (participant.person_source_value, participant.name) == ("PID2", "Doe^Jane")
