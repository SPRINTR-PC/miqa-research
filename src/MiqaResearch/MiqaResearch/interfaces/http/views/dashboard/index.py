from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from MiqaResearch.readers.project_archive import get_user_projects


@login_required
async def index(request):
    user = await request.auser()
    show_archived = request.GET.get("archived") == "1"
    projects = await get_user_projects(user, archived=show_archived)

    # Skip the list only for a user with a single project overall, so the Archived filter stays reachable.
    if len(projects) == 1 and not show_archived and not await get_user_projects(user, archived=True):
        return redirect('dashboard_project', project_id=projects[0].id)

    return render(request, '01_dashboard/index.html', {'projects': projects, 'show_archived': show_archived})
