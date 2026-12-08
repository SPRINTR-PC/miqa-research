"""Project Settings tab visibility (#450): PI, Project Admin, staff and superusers only."""
import pytest

from MiqaResearch.readers.project_settings_permissions import project_settings_permissions_for_roles


@pytest.mark.parametrize("role", ["PI", "Admin"])
def test_pi_and_admin_may_view(role):
    assert project_settings_permissions_for_roles(role_names=[role]).can_view


@pytest.mark.parametrize(
    "role", ["Investigator", "Data Manager", "Contributor", "Annotator", "Participant Recruiter", "Site PI"])
def test_other_roles_may_not_view(role):
    assert not project_settings_permissions_for_roles(role_names=[role]).can_view


def test_no_role_may_not_view():
    assert not project_settings_permissions_for_roles(role_names=[]).can_view


def test_staff_and_superuser_may_view():
    assert project_settings_permissions_for_roles(role_names=[], is_staff=True).can_view
    assert project_settings_permissions_for_roles(role_names=[], is_superuser=True).can_view
