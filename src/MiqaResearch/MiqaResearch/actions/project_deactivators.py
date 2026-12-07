"""Project deactivators (#453, spec #449, ADR 0037): callables run inside the archive transaction, each taking the
project. ETL Bindings are the first; the future Workflows map appends its own. Unarchive has no reactivation hook
-- whatever a deactivator switched off is re-enabled by hand."""
from collections.abc import Callable

from django.utils import timezone

from contract.constants.etl import ETL_JOB_STATUS_FAILED, ETL_JOB_STATUS_PENDING

from MiqaResearch.data.models import EtlJob, PipelineBinding, ResearchProject

PROJECT_ARCHIVED_REASON = "project_archived"


def deactivate_etl_bindings(project: ResearchProject) -> None:
    """Every Binding inactive; pending Jobs cancelled (failed with reason `project_archived`, never retried).
    Running Jobs finish their sandbox and fail at the loader guard."""
    PipelineBinding.objects.filter(project=project).update(active=False)
    now = timezone.now()
    for job in EtlJob.objects.filter(binding__project=project, status=ETL_JOB_STATUS_PENDING):
        job.status = ETL_JOB_STATUS_FAILED
        job.finished_at = now
        note = f"[orchestrator] {PROJECT_ARCHIVED_REASON}: cancelled when the project was archived"
        job.log = f"{job.log}\n{note}" if job.log else note
        job.save(update_fields=["status", "finished_at", "log"])


PROJECT_DEACTIVATORS: list[Callable[[ResearchProject], None]] = [deactivate_etl_bindings]


def run_project_deactivators(project: ResearchProject) -> None:
    for deactivator in PROJECT_DEACTIVATORS:
        deactivator(project)
