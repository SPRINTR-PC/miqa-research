"""Project Settings tab permissions (#450, spec #449): the single source of truth for who may see the tab.
PI, Project Admin, staff and superusers see it; everyone else gets a 404. The Archive Custodian of an archived project
also sees the tab, with only the Archive section (#455).
"""
from dataclasses import dataclass

from contract.constants.research_project_role import PROJECT_ROLE_ADMIN, PROJECT_ROLE_PI

PROJECT_SETTINGS_ROLES = (PROJECT_ROLE_PI, PROJECT_ROLE_ADMIN)


@dataclass(frozen=True)
class ProjectSettingsPermissions:
    is_superuser: bool
    role_names: frozenset[str]
    is_staff: bool = False
    is_custodian: bool = False

    @property
    def is_manager(self) -> bool:
        """PI, Project Admin, staff, superusers: the full tab."""
        return self.is_superuser or self.is_staff or bool(self.role_names.intersection(PROJECT_SETTINGS_ROLES))

    @property
    def can_view(self) -> bool:
        return self.is_manager or self.is_custodian

    @property
    def can_edit_general(self) -> bool:
        return self.is_manager

    @property
    def can_archive(self) -> bool:
        """Archive, unarchive (spec #449)."""
        return self.is_manager

    @property
    def can_edit_archive_settings(self) -> bool:
        """Custodian, Deletion Eligible Date, monitor flag of an archived project; never the Custodian (#455)."""
        return self.is_manager

    @property
    def can_delete_data(self) -> bool:
        """Role gate for the data deletion action (ADR 0038): the Custodian or a Superuser, not other staff. The
        project state (archived, date reached, no open run) is checked by `decide_data_deletion`."""
        return self.is_superuser or self.is_custodian

    @property
    def can_see_custodian_warning(self) -> bool:
        return self.is_superuser or self.is_staff


def project_settings_permissions_for_roles(
        *, role_names, is_superuser: bool = False, is_staff: bool = False,
        is_custodian: bool = False) -> ProjectSettingsPermissions:
    return ProjectSettingsPermissions(
        is_superuser=is_superuser, role_names=frozenset(role_names), is_staff=is_staff, is_custodian=is_custodian)


async def get_project_settings_permissions(request, project) -> ProjectSettingsPermissions:
    from MiqaResearch.readers.project_archive import is_archive_custodian
    from MiqaResearch.readers.research_project_reader import get_user_project_role_list

    user = await request.auser()
    role_names = {role["name"] for role in await get_user_project_role_list(user, project)}
    return project_settings_permissions_for_roles(
        is_superuser=user.is_superuser, is_staff=user.is_staff, role_names=role_names,
        is_custodian=await is_archive_custodian(user, project.id))
