from asgiref.sync import async_to_sync
from django.contrib import admin
from unfold.admin import ModelAdmin

from MiqaResearch.actions.project_documents import hard_delete_document_version, hard_delete_project_document
from MiqaResearch.data.models import ProjectDocument, ProjectDocumentVersion


class _SuperuserHardDeleteAdmin(ModelAdmin):
    """Django admin is the only delete path for Project Documents: superusers only, through the hard-delete
    action (which also removes stored files). The models refuse every other delete."""

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self.delete_model(request, obj)


@admin.register(ProjectDocument)
class ProjectDocumentAdmin(_SuperuserHardDeleteAdmin):
    list_display = ("label", "kind", "project", "created_at")
    list_filter = ("kind", "project")
    search_fields = ("label",)

    def delete_model(self, request, obj):
        async_to_sync(hard_delete_project_document)(user=request.user, document=obj)


@admin.register(ProjectDocumentVersion)
class ProjectDocumentVersionAdmin(_SuperuserHardDeleteAdmin):
    list_display = ("document", "number", "valid_from", "reference", "uploaded_at", "deprecated_at")
    list_filter = ("document__project",)
    search_fields = ("reference", "sha256")

    def delete_model(self, request, obj):
        async_to_sync(hard_delete_document_version)(user=request.user, version=obj)
