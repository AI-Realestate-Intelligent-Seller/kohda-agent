"""A project's own database (owners and admins only, never from an app's chat panel):

  GET    /workspaces/{id}/projects/{pid}/database   what's connected, and the last changes Kohda made there
  PUT    /workspaces/{id}/projects/{pid}/database   {secret: the connection string, allowChanges}: tried first, then saved
  PATCH  /workspaces/{id}/projects/{pid}/database   {allowChanges}
  DELETE /workspaces/{id}/projects/{pid}/database   disconnect: the saved password is deleted
  POST   /workspaces/{id}/projects/{pid}/database/auto   {address?}: connect through the app itself, nothing to paste. Looks
         for Kohda's route in the app first; when it isn't there, a coding task adds it
  POST   /workspaces/{id}/projects/{pid}/database/hosted {service: supabase | firebase, project?}: an app with no server
         of its own, through its owner's sign-in there. Answers {connect: address} to sign in first, or {choices} to pick from

The password is never sent back."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import connections
from kohda.cloud.models import User
from kohda.cloud.security import Me, Repo, member_of
from kohda.coding import service as desk
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.database import auto, connect, firebase, supabase
from kohda.database import chat as databases
from kohda.database.engines import LABELS
from kohda.database.repository import DatabaseRepo
from kohda.panel import service as panels
from kohda.projects import service as projects

router = APIRouter(prefix="/workspaces/{workspace_id}/projects/{project_id}/database", tags=["Project database"],
                   route_class=TracedRoute)


class ConnectBody(BaseModel):
    secret: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]
    allowChanges: bool = True  # noqa: N815


class ChangesBody(BaseModel):
    allowChanges: bool  # noqa: N815


SERVICES = {"supabase": supabase, "firebase": firebase}


class HostedBody(BaseModel):
    service: Literal["supabase", "firebase"]
    project: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""


class AutoBody(BaseModel):
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


async def _managed(workspace_id: str, project_id: str, me: User, r: Repo) -> DatabaseRepo:
    ws = await member_of(workspace_id, me, r)
    pr, repo = projects.repo(), databases.repo()
    if not pr or not repo or not await pr.project(ws.id, project_id):
        raise KohdaError(404, "not_found", "No such project.")
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can use the project's database.")
    return repo


async def _uses(project_id: str) -> set[str]:
    """Supabase or Firebase, when onboarding saw them in the app's code."""
    pr = projects.repo()
    project = await pr.project_by_id(project_id) if pr else None
    use = project and (project.approved_profile_id or project.latest_profile_id)
    sp = await pr.profile(project_id, use) if pr and use else None
    stack = " ".join(sp.effective().stack.frameworks).lower() if sp else ""
    return {s for s in SERVICES if s in stack}


async def _auto(repo: DatabaseRepo, project_id: str) -> dict | None:
    """How far connecting through the app is, with its coding task."""
    link = await repo.link(project_id)
    if not link:
        return None
    task = await desk.repo().get(project_id, link.task_id) if link.task_id and desk._repo else None
    state = link.state
    if state == "building" and (not task or task.status not in auto.RUNNING):
        state = "failed"  # stopped, rejected or failed: nothing is on its way
    return {"state": state, "error": link.error, "task": {"id": task.id, "number": task.number, "status": task.status} if task else None}


async def _view(repo: DatabaseRepo, project_id: str, tables: int | None = None) -> dict:
    db = await repo.get(project_id)
    changes = [{"by": c.user_name, "summary": c.summary, "sql": c.sql, "rows": c.row_count, "at": c.created_at.isoformat()}
               for c in await repo.changes(project_id, 20)]
    return {"database": {"host": db.host, "port": db.port, "name": db.dbname, "user": db.username,
                         "allowChanges": db.allow_changes, "updatedAt": db.updated_at.isoformat(),
                         "engine": LABELS.get(db.engine, db.engine), "viaApp": db.via_app} if db else None,
            "auto": await _auto(repo, project_id), "canAuto": auto.available(),
            "services": [{"name": s, "available": connections.available(s), "used": s in await _uses(project_id)} for s in SERVICES],
            "changes": changes, **({"tables": tables} if tables is not None else {})}


@router.get("")
async def read(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    auto.look(project_id)  # only while waiting for the app's change to be live; the page asks again and sees it
    return await _view(repo, project_id)


@router.post("/auto")
async def connect_through_app(workspace_id: str, project_id: str, me: Me, r: Repo, body: AutoBody | None = None) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    if not auto.available():
        raise KohdaError(501, "not_available", "KOHDA_TOKEN_KEY isn't set on this Kohda, so it can't connect to apps.")
    link = await repo.link(project_id)
    running = await desk.repo().get(project_id, link.task_id) if link and link.task_id and link.state == "building" else None
    if running and running.status in auto.RUNNING:
        raise KohdaError(409, "install_running", f"Task #{running.number} is already adding it.")
    address = (body.address if body else "").rstrip("/")
    if address:
        address = panels.origin_of(address if "://" in address else f"https://{address}") or ""
        if not address:
            raise KohdaError(400, "bad_address", "Write the app's address like https://app.example.com")
    if link and link.path:  # the route was added before
        link.addresses = [*([address] if address else []), *[a for a in link.addresses if a != address]][:8]
        link.user_id = me.id
        waiting = link.state == "waiting"
        await repo.save_link(link)
        if await auto.try_connect(project_id, now_please=True):
            return await _view(repo, project_id)
        if waiting or address:  # still on its way, or not at that address: a new task wouldn't help
            return await _view(repo, project_id)
    project = await projects.repo().project(workspace_id, project_id)  # type: ignore[union-attr]
    if not project or not project.approved_profile_id:
        raise KohdaError(409, "not_approved", "Approve the project's profile first.")
    ws = await member_of(workspace_id, me, r)
    panel = await panels.repo().panel(project_id) or await panels.repo().create(project_id)
    task = await desk.create(ws.id, project, desk.caller_for(ws.id, me.id, ws.role), me.id, auto.TITLE, auto.request(panel.public_id))
    await auto.begin(project_id, task.id, me.id)
    return await _view(repo, project_id)


@router.put("")
async def save(workspace_id: str, project_id: str, body: ConnectBody, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    if not settings().token_key:
        raise KohdaError(501, "not_available", "KOHDA_TOKEN_KEY isn't set on this Kohda, so passwords can't be kept.")
    try:
        params = connect.parse(body.secret)
        found = await connect.tables(params)
    except connect.DbError as e:
        raise KohdaError(400, "cannot_connect", str(e)) from None
    await repo.save(project_id, params, body.allowChanges, me.id)
    return await _view(repo, project_id, len(found))


@router.post("/hosted")
async def connect_hosted(workspace_id: str, project_id: str, body: HostedBody, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    label = connections.LABELS[body.service]
    if not connections.available(body.service):
        raise KohdaError(501, "not_available", f"{label} isn't set up on this Kohda yet.")
    who = desk.caller_for(workspace_id, me.id)
    back = f"/w/{workspace_id}/projects/{project_id}?database={body.service}"
    sign_in = {"connect": connections.start_link(workspace_id, back)[body.service]}
    if body.service not in await connections.connected(who):
        return sign_in
    service = SERVICES[body.service]
    try:
        found = await service.projects(who)
        panel = await panels.repo().panel(project_id)
        issuer = panel.auth_issuer if panel else ""  # the app's own sign-in names its project
        chosen = next((p for p in found if p["id"] == body.project), None) if body.project else (
            next((p for p in found if issuer and re.search(rf"(//|/){re.escape(p['id'])}(\.supabase\.co|$)", issuer)), None)
            or (found[0] if len(found) == 1 else None))
        if not chosen:
            if not found:
                raise KohdaError(404, "none_found", f"That {label} account has no projects. Connect the account your app uses.")
            return {"choices": found[:100], **sign_in}
        params, count = await service.connect(who.id, chosen["id"], chosen["name"])
    except connect.DbError as e:
        raise KohdaError(400, "cannot_connect", str(e)) from None
    before = await repo.get(project_id)
    await repo.save(project_id, params, before.allow_changes if before else True, me.id)
    return await _view(repo, project_id, count)


@router.patch("")
async def change(workspace_id: str, project_id: str, body: ChangesBody, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    await repo.set_allow_changes(project_id, body.allowChanges)
    return await _view(repo, project_id)


@router.delete("")
async def disconnect(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    await repo.delete(project_id)
    link = await repo.link(project_id)
    if link:  # it must not connect again by itself
        link.state, link.error = "off", ""
        await repo.save_link(link)
    return await _view(repo, project_id)
