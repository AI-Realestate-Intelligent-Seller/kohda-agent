"""Coding desk (Phase 4): changes to an onboarded project's code. Everyone in the workspace sees the tasks; owners and
admins start and decide them.

  GET  /workspaces/{id}/projects/{pid}/coding                 the project's tasks
  POST /workspaces/{id}/projects/{pid}/coding {title, details}   start one: the AI writes a plan first
  GET  /workspaces/{id}/projects/{pid}/coding/{tid}           one task (syncs it with the AI; checks once it's ready)
  POST …/coding/{tid}/plan {details}   change the request; a new plan     · POST …/coding/{tid}/build   "Build it"
  POST …/coding/{tid}/changes {text}   ask for a change to the work       · POST …/coding/{tid}/approve merge the PR
  POST …/coding/{tid}/reject           close the PR, delete the branch    · POST …/coding/{tid}/cancel"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud.models import User, Workspace
from kohda.cloud.security import Me, Repo, member_of
from kohda.coding import service as desk
from kohda.coding.models import Task
from kohda.core.errors import KohdaError
from kohda.projects import service as projects
from kohda.projects.github_source import valid_branch
from kohda.projects.models import Project

router = APIRouter(prefix="/workspaces/{workspace_id}/projects/{project_id}/coding", tags=["Coding desk"],
                   route_class=TracedRoute)

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20_000)]
Change = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=20_000)]


class NewTask(BaseModel):
    title: Title
    details: Text = ""
    baseBranch: str | None = None  # noqa: N815  where the work starts and Approve merges (default: the project's branch)


class PlanBody(BaseModel):
    details: Change


class ChangesBody(BaseModel):
    text: Change


async def _project(workspace_id: str, project_id: str, me: User, r: Repo, *, manage: bool = False) -> tuple[Workspace, Project]:
    ws = await member_of(workspace_id, me, r)
    pr = projects.repo()
    project = await pr.project(ws.id, project_id) if pr else None
    if not project:
        raise KohdaError(404, "not_found", "No such project.")
    if manage and ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can start and approve coding tasks.")
    return ws, project


async def _task(project: Project, task_id: str) -> Task:
    task = await desk.repo().get(project.id, task_id)
    if not task:
        raise KohdaError(404, "not_found", "No such task.")
    return task


@router.get("")
async def list_tasks(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r)
    tasks = await desk.repo().list(project.id)
    return {"tasks": [{k: v for k, v in t.as_json().items() if k not in ("log", "plan", "summary", "files")} for t in tasks]}


@router.post("", status_code=201)
async def start(workspace_id: str, project_id: str, body: NewTask, me: Me, r: Repo) -> dict:
    ws, project = await _project(workspace_id, project_id, me, r, manage=True)
    if body.baseBranch and not valid_branch(body.baseBranch):
        raise KohdaError(400, "bad_branch", "That isn't a valid branch name.")
    task = await desk.create(ws.id, project, desk.caller_for(ws.id, me.id, ws.role), me.id, body.title, body.details,
                             body.baseBranch)
    return task.as_json()


@router.get("/{task_id}")
async def read(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r)
    task = await desk.sync(await _task(project, task_id), project)
    return {**task.as_json(), **await desk.extras(task, project)}


@router.post("/{task_id}/plan")
async def change_plan(workspace_id: str, project_id: str, task_id: str, body: PlanBody, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.replan(await _task(project, task_id), project, body.details)).as_json()


@router.post("/{task_id}/build")
async def build(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.build(await _task(project, task_id), project)).as_json()


@router.post("/{task_id}/changes")
async def changes(workspace_id: str, project_id: str, task_id: str, body: ChangesBody, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.ask_changes(await _task(project, task_id), body.text)).as_json()


@router.post("/{task_id}/approve")
async def approve(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    ws, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.approve(await _task(project, task_id), project, desk.caller_for(ws.id, me.id, ws.role))).as_json()


@router.post("/{task_id}/reject")
async def reject(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    ws, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.reject(await _task(project, task_id), project, desk.caller_for(ws.id, me.id, ws.role))).as_json()


@router.post("/{task_id}/cancel")
async def cancel(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.cancel(await _task(project, task_id))).as_json()
