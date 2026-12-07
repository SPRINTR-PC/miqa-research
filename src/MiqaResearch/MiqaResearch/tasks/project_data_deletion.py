"""Background run of an Archived Project data deletion (#456); logic in actions/project_data_deletion.py."""
from django.tasks import task

from MiqaResearch.actions.project_data_deletion import run_project_data_deletion


@task
def run_project_data_deletion_task(deletion_id: str) -> dict:
    row = run_project_data_deletion(deletion_id)
    return {"deletion_id": str(row.pk), "status": row.status}
