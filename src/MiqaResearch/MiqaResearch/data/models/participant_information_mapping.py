from uuid import uuid7

from django.contrib.auth import get_user_model
from django.db import models

from .project_document import ProjectDocumentVersion
from .research_project import ResearchProject

User = get_user_model()


class ParticipantInformationMapping(models.Model):
    """Per project: a source system's participant-information label (normalised) -> a `participant_information`
    Document Version of the same project (#460). Drives `ParticipantConsent.participant_information_document_version`."""
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    project = models.ForeignKey(
        ResearchProject, on_delete=models.CASCADE, related_name="participant_information_mappings", db_index=True)
    source_label = models.CharField(max_length=100, help_text="Normalised: see helpers.participant_information_label.")
    document_version = models.ForeignKey(
        # PROTECT: a version still mapped (or linked from consents) cannot vanish silently.
        ProjectDocumentVersion, on_delete=models.PROTECT, related_name="participant_information_mappings")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mires_participant_information_mapping"
        ordering = ["source_label"]
        constraints = [
            models.UniqueConstraint(fields=["project", "source_label"], name="uniq_pi_mapping_project_label"),
        ]

    def __str__(self):
        return f"{self.source_label} -> {self.document_version}"
