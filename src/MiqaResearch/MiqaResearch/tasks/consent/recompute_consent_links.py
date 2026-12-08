from django.tasks import task

from contract.constants.celery import QUEUE_CALCULATE_CONSENT_STATISTICS
from MiqaResearch.actions.participant_information_mapping import recompute_consent_links


@task(queue_name=QUEUE_CALCULATE_CONSENT_STATISTICS)
def recompute_project_consent_links(project_id: str) -> None:
    """Relinks every consent of the project to its Participant Information Mapping's Document Version (#460).
    Idempotent; queued when a mapping change touches more consents than the bulk threshold."""
    recompute_consent_links(project_id)
