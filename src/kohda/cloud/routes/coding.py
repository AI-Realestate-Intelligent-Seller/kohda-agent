"""Coding desk (Phase 4): changes to an onboarded project's code. Everyone in the workspace sees the tasks; owners and
admins start and decide them. An app's chat panel reaches its own project's tasks for the app's owner or admins only.
{tid} is a task's id or its number.

  GET  /workspaces/{id}/projects/{pid}/coding                 the project's tasks, and their totals (cost and time)
  POST /workspaces/{id}/projects/{pid}/coding {title, details}   start one: the AI writes a plan first
  GET  /workspaces/{id}/projects/{pid}/coding/{tid}           one task (syncs it with the AI; checks once it's ready)
  POST …/coding/{tid}/preview          {url, expiresAt}: Kohda's own preview, for anyone with the link, one hour
  POST …/coding/{tid}/plan {details}   change the request; a new plan     · POST …/coding/{tid}/build   "Build it"
  POST …/coding/{tid}/changes {text}   ask for a change to the work       · POST …/coding/{tid}/approve merge the PR
  POST …/coding/{tid}/reject           close the PR, delete the branch    · POST …/coding/{tid}/cancel"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud.models import User
from kohda.cloud.security import Me, Repo, coder_of, member_of
from kohda.coding import costs, previews
from kohda.coding import service as desk
from kohda.coding.models import Task
from kohda.coding.plan import MAX_QUESTIONS
from kohda.core.caller import Caller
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


class Answer(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20_000)] = ""  # empty: the AI decides


class PlanBody(BaseModel):
    """What should be different in the plan, or the answers to its questions. The request itself stays."""

    change: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] = ""
    answers: list[Answer] = Field(default_factory=list, max_length=MAX_QUESTIONS)


class ChangesBody(BaseModel):
    text: Change


@dataclass(frozen=True)
class Member:
    """Who is acting, as the workspace knows them. In an app's chat panel: the owner or admin the app user is."""

    workspace_id: str
    user_id: str
    role: str

    @property
    def manages(self) -> bool:
        return self.role in ("owner", "admin")

    @property
    def caller(self) -> Caller:
        return desk.caller_for(self.workspace_id, self.user_id, self.role)


async def _project(workspace_id: str, project_id: str, me: User, r: Repo, *, manage: bool = False) -> tuple[Member, Project]:
    if me.panel_project:  # inside an app: only its own project, and only for its owner or admins (a verified email)
        ws = await member_of(workspace_id, me, r, panel=True)
        coder = await coder_of(ws.id, me, r) if project_id == me.panel_project else None
        if not coder:
            raise KohdaError(404, "not_found", "No such project.")
        who = Member(ws.id, coder.user.id, coder.role)
    else:
        ws = await member_of(workspace_id, me, r)
        who = Member(ws.id, me.id, ws.role)
    pr = projects.repo()
    project = await pr.project(ws.id, project_id) if pr else None
    if not project:
        raise KohdaError(404, "not_found", "No such project.")
    if projects.is_self(project):  # Kohda's own code: its developers, whatever their role here, and nobody else
        if me.panel_project or not projects.is_developer(me.email):
            raise KohdaError(404, "not_found", "No such project.")
        who = Member(ws.id, me.id, "admin")
    if manage and not who.manages:
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can start and approve coding tasks.")
    return who, project


async def _task(project: Project, task_id: str) -> Task:
    """By its id, or by its number (what the chat knows it by)."""
    if task_id.isdecimal():
        return await desk.by_number(project.id, int(task_id))
    task = await desk.repo().get(project.id, task_id)
    if not task:
        raise KohdaError(404, "not_found", "No such task.")
    return task


@router.get("")
async def list_tasks(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r)
    tasks = await desk.repo().list(project.id)
    return {"tasks": [{k: v for k, v in t.as_json().items() if k not in ("log", "plan", "summary", "files")} for t in tasks],
            "stats": costs.stats(await desk.repo().summaries(project.workspace_id, project.id))}


@router.post("", status_code=201)
async def start(workspace_id: str, project_id: str, body: NewTask, me: Me, r: Repo) -> dict:
    who, project = await _project(workspace_id, project_id, me, r, manage=True)
    if body.baseBranch and not valid_branch(body.baseBranch):
        raise KohdaError(400, "bad_branch", "That isn't a valid branch name.")
    task = await desk.create(who.workspace_id, project, who.caller, who.user_id, body.title, body.details,
                             body.baseBranch)
    return task.as_json()


@router.get("/{task_id}")
async def read(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    who, project = await _project(workspace_id, project_id, me, r)
    task = await desk.sync(await _task(project, task_id), project)
    return {**task.as_json(), **await desk.extras(task, project), "canDecide": who.manages}


@router.post("/{task_id}/preview", summary="A link to the work's preview: no sign-in, for one hour")
async def preview(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r)
    task = await _task(project, task_id)
    found = await previews.link(task.id) if task.status == "ready" else None
    if not found:
        raise KohdaError(404, "no_preview", "There is no preview of this task.")
    return found


@router.post("/{task_id}/plan")
async def change_plan(workspace_id: str, project_id: str, task_id: str, body: PlanBody, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.replan(await _task(project, task_id), project, body.change,
                               [(a.question, a.answer) for a in body.answers])).as_json()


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
    who, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.approve(await _task(project, task_id), project, who.caller)).as_json()


@router.post("/{task_id}/reject")
async def reject(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    who, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.reject(await _task(project, task_id), project, who.caller)).as_json()


@router.post("/{task_id}/cancel")
async def cancel(workspace_id: str, project_id: str, task_id: str, me: Me, r: Repo) -> dict:
    _, project = await _project(workspace_id, project_id, me, r, manage=True)
    return (await desk.cancel(await _task(project, task_id))).as_json()
