"""Archived Project freeze (#452, spec #449, ADR 0037). Every project-scoped action calls `require_project_writable`
(async) or `require_project_writable_sync` first. Exempt actions are listed in tests/test_project_guard.py."""
from uuid import UUID

from MiqaResearch.actions.viewer_exceptions import ViewerActionError
from MiqaResearch.data.models import ResearchProject
from MiqaResearch.readers.project_archive import is_project_archived_sync, is_project_writable


class ProjectArchived(ViewerActionError):
    """The project is archived and read-only. Dashboard views show the message, the viewer API answers 409."""

    def __init__(self, message: str = "This project is archived and read-only."):
        super().__init__(message)


async def require_project_writable(project: ResearchProject | UUID) -> None:
    """`project` is the row or its primary key (an object that only carries `project_id`)."""
    if not await is_project_writable(project):
        raise ProjectArchived()


def require_project_writable_sync(project: ResearchProject | UUID) -> None:
    if is_project_archived_sync(project):
        raise ProjectArchived()
