"""Archived Project data deletion reads (#456, spec #449, ADR 0038): what a run deletes (per-category scopes and
counts), who may start one, and the derived "data deleted" state. The actions delete exactly these scopes."""
import datetime
from dataclasses import dataclass

from asgiref.sync import sync_to_async
from django.apps import apps
from django.db.models import Q
from django.utils import timezone
from oauth2_provider.models import get_application_model

from MiqaResearch.data.models import (
    ConsentDailyActiveSummary,
    DerivedObjectProvenance,
    DicomFile,
    DicomSeries,
    DicomStudy,
    EtlJob,
    EtlJobInput,
    EtlPendingGroup,
    EtlProcessedFile,
    Measurement,
    ParsedPromForm,
    ParticipantConsent,
    ParticipantKey,
    ProjectDataDeletion,
    PromData,
    ResearchProject,
    StudyParticipant,
    VisitOccurrence,
)
from MiqaResearch.data.models.project_data_deletion import DELETION_OPEN_STATUSES, DELETION_STATUS_COMPLETED
from MiqaResearch.readers.project_archive import get_open_archive, is_archive_custodian

BLOCK_NOT_ALLOWED = "not_allowed"
BLOCK_NOT_ARCHIVED = "not_archived"
BLOCK_RUN_OPEN = "run_open"
BLOCK_NO_DATE = "no_date"
BLOCK_DATE_NOT_REACHED = "date_not_reached"


def _participant_information_mappings(project):
    """ParticipantInformationMapping (#460) is looked up by name so this works before and after that model lands;
    absent, the category is empty. Consents (which reference it) are deleted first."""
    try:
        model = apps.get_model("data", "ParticipantInformationMapping")
    except LookupError:
        return ResearchProject.objects.none()
    return model.objects.filter(project=project)


def _dicom_files(project):
    return DicomFile.objects.filter(Q(series__study__participant_key__project=project) | Q(research_project=project))


# (key, label, scope), in FK-dependency order: each category only needs the earlier ones gone.
CATEGORIES = [
    ("consents", "Participant consents",
     lambda p: ParticipantConsent.objects.filter(study_participant__research_project=p)),
    ("participant_information_mappings", "Participant information mappings", _participant_information_mappings),
    ("consent_summaries", "Consent daily summaries",
     lambda p: ConsentDailyActiveSummary.objects.filter(research_project=p)),
    ("annotations", "Annotations and Segmentations (provenance)",
     lambda p: DerivedObjectProvenance.objects.filter(series__study__participant_key__project=p)),
    ("dicom_files", "DICOM files (rows and blobs)", _dicom_files),
    ("dicom_series", "DICOM series", lambda p: DicomSeries.objects.filter(study__participant_key__project=p)),
    ("dicom_studies", "DICOM studies", lambda p: DicomStudy.objects.filter(participant_key__project=p)),
    ("measurements", "Measurements",
     lambda p: Measurement.objects.filter(Q(person__research_project=p) | Q(etl_job__binding__project=p))),
    ("visits", "Visits", lambda p: VisitOccurrence.objects.filter(person__research_project=p)),
    ("participant_keys", "Participant keys", lambda p: ParticipantKey.objects.filter(project=p)),
    ("participants", "Participants", lambda p: StudyParticipant.objects.filter(research_project=p)),
    ("parsed_proms", "Parsed PROM forms", lambda p: ParsedPromForm.objects.filter(prom_file__project=p)),
    ("proms", "PROM files", lambda p: PromData.objects.filter(project=p)),
    ("etl_raw_copies", "Platform-held raw copies",
     lambda p: EtlJobInput.objects.filter(job__binding__project=p).exclude(raw_bucket_key="")),
    ("etl_jobs", "ETL Jobs and inputs", lambda p: EtlJob.objects.filter(binding__project=p)),
    ("etl_ledger", "ETL processed-file ledger", lambda p: EtlProcessedFile.objects.filter(binding__project=p)),
    ("etl_pending_groups", "ETL pending groups", lambda p: EtlPendingGroup.objects.filter(binding__project=p)),
    ("api_clients", "API Client bindings and tokens",
     lambda p: get_application_model().objects.filter(client_binding__research_project=p)),
    ("pseudonymisation_salt", "Pseudonymisation salt",
     lambda p: ResearchProject.objects.filter(pk=p.pk).exclude(
         Q(dicom_hashuid_salt_key__isnull=True) | Q(dicom_hashuid_salt_key=""))),
]


def category_scope(project, key):
    return next(scope for category_key, _label, scope in CATEGORIES if category_key == key)(project)


def count_project_data(project: ResearchProject) -> list[tuple[str, str, int]]:
    """(key, label, rows still present) per category."""
    return [(key, label, scope(project).count()) for key, label, scope in CATEGORIES]


acount_project_data = sync_to_async(count_project_data)


@dataclass(frozen=True)
class DeletionDecision:
    allowed: bool
    reason: str | None = None


def decide_data_deletion(
        *, is_custodian: bool, is_superuser: bool, is_archived: bool, open_run: bool,
        deletion_eligible_date: datetime.date | None, today: datetime.date) -> DeletionDecision:
    """ADR 0038: Custodian or Superuser, archived, no open run, date set and reached (NULL blocks everyone)."""
    if not (is_custodian or is_superuser):
        return DeletionDecision(False, BLOCK_NOT_ALLOWED)
    if not is_archived:
        return DeletionDecision(False, BLOCK_NOT_ARCHIVED)
    if open_run:
        return DeletionDecision(False, BLOCK_RUN_OPEN)
    if deletion_eligible_date is None:
        return DeletionDecision(False, BLOCK_NO_DATE)
    if deletion_eligible_date > today:
        return DeletionDecision(False, BLOCK_DATE_NOT_REACHED)
    return DeletionDecision(True)


async def has_open_data_deletion(project: ResearchProject) -> bool:
    return await ProjectDataDeletion.objects.filter(project=project, status__in=DELETION_OPEN_STATUSES).aexists()


async def get_data_deletion_decision(user, project: ResearchProject) -> DeletionDecision:
    open_archive = await get_open_archive(project)
    return decide_data_deletion(
        is_custodian=await is_archive_custodian(user, project.pk), is_superuser=user.is_superuser,
        is_archived=open_archive is not None, open_run=await has_open_data_deletion(project),
        deletion_eligible_date=open_archive.deletion_eligible_date if open_archive else None,
        today=timezone.localdate())


async def get_data_deleted_at(project: ResearchProject) -> datetime.datetime | None:
    """When the latest completed deletion finished; derived from the record."""
    row = await ProjectDataDeletion.objects.filter(
        project=project, status=DELETION_STATUS_COMPLETED).order_by("-finished_at").afirst()
    return row.finished_at if row else None


async def get_data_deletion_runs(project: ResearchProject) -> list[ProjectDataDeletion]:
    queryset = ProjectDataDeletion.objects.filter(project=project).select_related("requested_by")
    return [row async for row in queryset]
