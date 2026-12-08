from uuid import uuid7

from django.contrib.auth import get_user_model
from django.db import models

from .research_project import ResearchProject

User = get_user_model()


class ProjectArchive(models.Model):
    """One archive cycle of a Research Project (ADR 0037). Append-only: unarchiving closes the row, archiving again
    adds a new one. `is_archived` is derived from the open row (`unarchived_at` null); at most one per project."""
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    project = models.ForeignKey(ResearchProject, on_delete=models.PROTECT, related_name="archives")
    archived_at = models.DateTimeField(auto_now_add=True)
    archived_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    reason_md = models.TextField()
    custodian = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    deletion_eligible_date = models.DateField(null=True, blank=True)
    unarchived_at = models.DateTimeField(null=True, blank=True)
    unarchived_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    unarchive_reason_md = models.TextField(blank=True, default="")

    class Meta:
        db_table = "mires_project_archive"
        ordering = ["-archived_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["project"], condition=models.Q(unarchived_at__isnull=True),
                name="uniq_open_project_archive_per_project"),
        ]

    def __str__(self):
        return f"{self.project} archived {self.archived_at}"
