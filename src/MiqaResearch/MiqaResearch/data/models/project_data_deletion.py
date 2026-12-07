from uuid import uuid7

from django.contrib.auth import get_user_model
from django.db import models

from .research_project import ResearchProject

User = get_user_model()

DELETION_STATUS_PENDING = "pending"
DELETION_STATUS_RUNNING = "running"
DELETION_STATUS_COMPLETED = "completed"
DELETION_STATUS_FAILED = "failed"
DELETION_OPEN_STATUSES = (DELETION_STATUS_PENDING, DELETION_STATUS_RUNNING)


class ProjectDataDeletion(models.Model):
    """One run of deleting an Archived Project's data (ADR 0038). Append-only: a failed run stays on record and is
    re-triggered as a new row that continues where it stopped. At most one open (pending/running) row per project."""
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    project = models.ForeignKey(ResearchProject, on_delete=models.PROTECT, related_name="data_deletions")
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    note_md = models.TextField()
    status = models.CharField(
        max_length=10, default=DELETION_STATUS_PENDING,
        choices=[(s, s) for s in (
            DELETION_STATUS_PENDING, DELETION_STATUS_RUNNING, DELETION_STATUS_COMPLETED, DELETION_STATUS_FAILED)])
    counts = models.JSONField(default=dict, blank=True, help_text="Rows deleted per category by this run")
    error = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mires_project_data_deletion"
        ordering = ["-requested_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["project"], condition=models.Q(status__in=DELETION_OPEN_STATUSES),
                name="uniq_open_project_data_deletion_per_project"),
        ]

    def __str__(self):
        return f"{self.project} data deletion {self.status}"
