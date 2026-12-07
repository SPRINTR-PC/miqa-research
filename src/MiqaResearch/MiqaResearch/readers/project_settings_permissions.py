"""Project Settings tab permissions (#450, spec #449): the single source of truth for who may see the tab.
PI, Project Admin, staff and superusers see it; everyone else gets a 404. (A Custodian-only variant arrives with the
archive-settings slice.)
"""
from dataclasses import dataclass

from contract.constants.research_project_role import PROJECT_ROLE_ADMIN, PROJECT_ROLE_PI

PROJECT_SETTINGS_ROLES = (PROJECT_ROLE_PI, PROJECT_ROLE_ADMIN)


@dataclass(frozen=True)
class ProjectSettingsPermissions:
    is_superuser: bool
    role_names: frozenset[str]
    is_staff: bool = False

    @property
    def can_view(self) -> bool:
        return self.is_superuser or self.is_staff or bool(self.role_names.intersection(PROJECT_SETTINGS_ROLES))

    @property
    def can_edit_general(self) -> bool:
        return self.can_view

    @property
    def can_archive(self) -> bool:
        """Archive, unarchive (spec #449): the same people who see the tab."""
        return self.can_view


def project_settings_permissions_for_roles(
        *, role_names, is_superuser: bool = False, is_staff: bool = False) -> ProjectSettingsPermissions:
    return ProjectSettingsPermissions(is_superuser=is_superuser, role_names=frozenset(role_names), is_staff=is_staff)


async def get_project_settings_permissions(request, project) -> ProjectSettingsPermissions:
    from MiqaResearch.readers.research_project_reader import get_user_project_role_list

    user = await request.auser()
    role_names = {role["name"] for role in await get_user_project_role_list(user, project)}
    return project_settings_permissions_for_roles(
        is_superuser=user.is_superuser, is_staff=user.is_staff, role_names=role_names)
