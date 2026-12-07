from uuid import uuid4, uuid7

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models

from contract.constants.project_document import PROJECT_DOCUMENT_KIND_CHOICES

from .project_document_storage import ProjectDocumentStorage
from .research_project import ResearchProject, ResearchProjectRole

User = get_user_model()

_HARD_DELETE_ONLY_MESSAGE = (
    "Project Documents are records and cannot be deleted by users; "
    "only a superuser may hard-delete one in Django admin.")


class ProjectDocumentQuerySet(models.QuerySet):
    def delete(self):
        # Instance.delete() (below) only catches a direct instance delete -- Django's bulk queryset delete
        # bypasses it and needs its own guard.
        raise ValidationError(_HARD_DELETE_ONLY_MESSAGE)


class ProjectDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    project = models.ForeignKey(
        # PROTECT: a project delete must not sneak ethics records past the no-delete rule.
        ResearchProject, on_delete=models.PROTECT, related_name="project_documents", db_index=True)
    kind = models.CharField(max_length=30, choices=PROJECT_DOCUMENT_KIND_CHOICES)
    label = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    visible_to_roles = models.ManyToManyField(
        ResearchProjectRole, blank=True, related_name="+",
        help_text="Empty means every member of the project may see the document.")

    objects = ProjectDocumentQuerySet.as_manager()

    class Meta:
        db_table = "mires_project_document"
        ordering = ["label"]

    def __str__(self):
        return self.label

    def delete(self, *args, **kwargs):
        raise ValidationError(_HARD_DELETE_ONLY_MESSAGE)

    def hard_delete(self):
        """Bypasses the no-delete guard. Only the superuser Django admin path may call this."""
        return super().delete()


class ProjectDocumentVersionQuerySet(models.QuerySet):
    def delete(self):
        raise ValidationError(_HARD_DELETE_ONLY_MESSAGE)


def project_document_version_upload_to(instance, filename):
    document = instance.document
    return f"PROJECT_DOCUMENTS/{document.project_id}/{document.id}/{instance.number}/{uuid4().hex}"


# Everything else on a Version is immutable once uploaded (a correction is a new Version).
MUTABLE_VERSION_FIELDS = frozenset({"change_note", "deprecated_at", "deprecated_by"})


class ProjectDocumentVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    document = models.ForeignKey(
        ProjectDocument, on_delete=models.CASCADE, related_name="versions", db_index=True)
    number = models.PositiveIntegerField(help_text="Per Document, assigned in order of upload.")
    file = models.FileField(
        upload_to=project_document_version_upload_to, storage=ProjectDocumentStorage(), blank=True, max_length=300)
    original_filename = models.CharField(max_length=255, blank=True, default="")
    content_type = models.CharField(max_length=255, blank=True, default="")
    size = models.PositiveBigIntegerField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True, default="", help_text="SHA-256 hex of the file bytes.")
    body_md = models.TextField(blank=True, default="", help_text="Markdown text, instead of a file.")
    valid_from = models.DateField()
    reference = models.CharField(max_length=200, blank=True, default="", help_text="E.g. a diarienummer.")
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    deprecated_at = models.DateTimeField(null=True, blank=True)
    deprecated_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    change_note = models.TextField(blank=True, default="")

    objects = ProjectDocumentVersionQuerySet.as_manager()

    class Meta:
        db_table = "mires_project_document_version"
        ordering = ["document", "-valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["document", "number"], name="uniq_project_document_version_number"),
            models.UniqueConstraint(fields=["document", "valid_from"], name="uniq_project_document_version_valid_from"),
            models.CheckConstraint(
                condition=(
                    (~models.Q(file="") & models.Q(body_md=""))
                    | (models.Q(file="") & ~models.Q(body_md=""))
                ),
                name="project_document_version_file_xor_body_md"),
        ]

    def __str__(self):
        return f"{self.document} v{self.number}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            update_fields = kwargs.get("update_fields")
            if update_fields is None or not set(update_fields) <= MUTABLE_VERSION_FIELDS:
                raise ValidationError(
                    "A Document Version's file, text and valid-from are immutable; upload a new version instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(_HARD_DELETE_ONLY_MESSAGE)

    def hard_delete(self):
        """Bypasses the no-delete guard. Only the superuser Django admin path may call this."""
        return super().delete()
