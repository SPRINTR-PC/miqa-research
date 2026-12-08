from django.contrib import admin
from unfold.admin import ModelAdmin

from MiqaResearch.data.models import ResearchProject, ResearchProjectRole, ResearchProjectUserRoleMap
from MiqaResearch.data.models.research_project import ResearchProjectClinicMap
from MiqaResearch.readers.project_archive import is_project_archived_sync


@admin.register(ResearchProject)
class ResearchProjectAdmin(ModelAdmin):
    list_display = ("name", "description",)
    list_display_links = ("name", "description",)
    list_filter = ("name",)
    search_fields = ("name", "description")
    change_form_before_template = "admin/research_project_archived_banner.html"

    def change_view(self, request, object_id, form_url="", extra_context=None):
        """Banner only (ADR 0037): the admin is not blocked on an archived project."""
        project = self.get_object(request, object_id)
        extra_context = (extra_context or {}) | {
            "project_archived": project is not None and is_project_archived_sync(project)}
        return super().change_view(request, object_id, form_url, extra_context)

    class Meta:
        model = ResearchProject


@admin.register(ResearchProjectRole)
class ResearchProjectRoleAdmin(ModelAdmin):
    list_display = ("name", "description", "created_at", "updated_at", "deleted_at")
    list_display_links = ("name", "description",  "created_at", "updated_at", "deleted_at")
    list_filter = ("name",)
    search_fields = ("name", "description")
    readonly_fields = ("created_at", "updated_at",)

    class Meta:
        model = ResearchProjectRole


@admin.register(ResearchProjectUserRoleMap)
class ResearchProjectUserRoleMapAdmin(ModelAdmin):
    list_display = ("user", "project", "role", "clinic",)
    list_display_links = ("user", "project", "role",)
    list_filter = ("project", "role")
    search_fields = ("user", "project",)

    class Meta:
        model = ResearchProjectUserRoleMap


@admin.register(ResearchProjectClinicMap)
class ResearchProjectClinicMapAdmin(ModelAdmin):
    list_display = ("project", "clinic",)
    list_display_links = ("project", "clinic",)
    list_filter = ("project", "clinic")
    search_fields = ("project", "clinic",)

    class Meta:
        model = ResearchProjectClinicMap
