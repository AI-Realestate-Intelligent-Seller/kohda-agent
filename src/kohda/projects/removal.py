"""Deleting a project whose chatbot is in its code: a coding task takes the chatbot out, and approving that task deletes
the project (coding/service.py approve). Rejecting or cancelling it leaves everything as it was."""

from __future__ import annotations

import logging
from typing import Any

from kohda.coding import service as desk
from kohda.coding.models import OPEN, Task
from kohda.core.errors import KohdaError
from kohda.panel import service as panels
from kohda.projects import service as projects
from kohda.projects.models import Project
from kohda.visitors import service as visitors

log = logging.getLogger("kohda.projects.removal")
TITLE = "Remove the Kohda chatbot"


async def _state(project: Project) -> tuple[Any, Any, list[Task], Task | None]:
    """The app's panel, the website's chat, the merged tasks that added them, and the newest removal."""
    tasks = await desk.repo().list(project.id)
    added = [t for t in tasks if t.status == "merged" and t.title in (panels.INSTALL_TITLE, visitors.INSTALL_TITLE)]
    return (await panels.repo().panel(project.id), await visitors.site_of(project.id), added,
            next((t for t in tasks if t.ends_project), None))


async def view(project: Project) -> dict:
    panel, site, added, task = await _state(project)
    return {"chatbot": bool(project.repo_full_name and (added or (panel and panel.enabled) or (site and site.enabled))),
            "task": {"taskId": task.id, "number": task.number, "status": task.status, "error": task.error,
                     "updatedAt": task.updated_at.isoformat()} if task else None}


async def start(project: Project, caller: Any, user_id: str) -> dict:
    panel, site, added, task = await _state(project)
    if task and task.status in OPEN:
        raise KohdaError(409, "removal_running", f"Task #{task.number} is already removing the chatbot.")
    for running in (panel and panel.install_task_id, site and site.install_task_id):
        adding = await desk.repo().get(project.id, running) if running else None
        if adding and adding.status in OPEN:
            raise KohdaError(409, "install_running", f"Task #{adding.number} is still adding the chatbot. Cancel or reject it first.")
    ids = [x.public_id for x in (panel, site) if x]
    files = sorted({f["path"] for t in added for f in [*t.files, *(f for x in t.extra for f in x.get("files") or [])]})
    await desk.create(project.workspace_id, project, caller, user_id, TITLE, request(ids, files), None, plan=False, ends_project=True)
    return await view(project)


def request(ids: list[str], files: list[str]) -> str:
    touched = "\nThe tasks that added it changed these files (they may have moved or changed since):\n" + "\n".join(f"- {f}" for f in files[:60]) if files else ""
    return f"""Take Kohda's chatbot out of this project's code, in every one of its repositories. The person asking knows nothing about
code: work everything out from the repos and ask them nothing. Afterwards the app works exactly as before, only without it.

Remove what is there only for Kohda:
1. The script tag or component that loads kohda-panel.js (data-panel or data-visitors{f"; its ids: {', '.join(ids)}" if ids else ""}), and any code that uses
   window.KohdaPanel.
2. The server routes made for it: /api/kohda-panel/token and /verify (or the prefix used instead), and Kohda's data route
   with its file (kohda-data.js, kohda-data.ts or kohda_data.py), with where they are registered.
3. Kohda's address in the Content-Security-Policy, and Kohda's exemptions from sign-in and CSRF checks.
4. Imports, types, settings and tests that nothing uses any more because of this. A package only when it was added for Kohda and nothing
   else uses it.

Search every repo for "kohda", in any case, to find all of it. Leave alone what the app uses for itself, even when Kohda
used it too: its sign-in, secrets, other chat tools, other parts of the Content-Security-Policy. Undo nothing else in the
files you touch, and change no database.
{touched}

In the summary, say in plain words what was removed, and that the button disappears once this change is live."""


async def finish(task: Task) -> bool:
    """The removal is merged: the project goes. True when it did."""
    pr = projects.repo()
    project = await pr.project(task.workspace_id, task.project_id) if pr else None
    if not pr or not project:
        return False
    await delete(project)
    log.info("project %s deleted: its chatbot is out of the code (task #%s)", project.id, task.number)
    return True


async def delete(project: Project) -> None:
    pr = projects.repo()
    assert pr
    latest = (await pr.latest_runs([project.id])).get(project.id)
    if latest and latest.active:
        await projects.runner().cancel(latest)
    await pr.delete_project(project.workspace_id, project.id)
