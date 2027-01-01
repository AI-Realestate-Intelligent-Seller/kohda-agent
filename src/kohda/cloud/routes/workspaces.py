"""The person's workspaces. GET /workspaces · POST /workspaces {name} · GET /workspaces/{id} ·
PATCH /workspaces/{id} {name} (owner or admin) · GET /workspaces/{id}/members ·
PATCH /workspaces/{id}/members/{userId} {role} (owner) · DELETE /workspaces/{id}/members/{userId} (owner, admins for
members, or anyone leaving) · GET /workspaces/{id}/settings · PUT /workspaces/{id}/settings (owner or admin).
Invites are in routes/invites.py."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from kohda.agents import service as agents
from kohda.api.tracing import TracedRoute
from kohda.cloud.models import InviteRole
from kohda.cloud.routes.views import member_view, workspace_view
from kohda.cloud.security import Me, Repo, member_of
from kohda.cloud.settings import WorkspaceSettings
from kohda.core.errors import KohdaError
from kohda.sequences import service as sequences

router = APIRouter(prefix="/workspaces", tags=["Workspaces"], route_class=TracedRoute)
MAX_WORKSPACES = 20  # per person, for now

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class WorkspaceBody(BaseModel):
    name: Name


@router.get("", summary="The person's workspaces")
async def list_workspaces(me: Me, r: Repo):
    return [workspace_view(w) for w in await r.workspaces(me.id)]


@router.post("", status_code=201, summary="Create a workspace (the person becomes its owner)")
async def create(body: WorkspaceBody, me: Me, r: Repo):
    if len(await r.workspaces(me.id)) >= MAX_WORKSPACES:
        raise KohdaError(409, "too_many", f"You can have up to {MAX_WORKSPACES} workspaces.")
    return workspace_view(await r.create_workspace(me.id, " ".join(body.name.split())))


@router.get("/{workspace_id}", summary="One workspace")
async def read(workspace_id: str, me: Me, r: Repo):
    return workspace_view(await member_of(workspace_id, me, r))


@router.patch("/{workspace_id}", summary="Rename a workspace (owner or admin)")
async def rename(workspace_id: str, body: WorkspaceBody, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can rename it.")
    await r.rename_workspace(ws.id, " ".join(body.name.split()))
    return workspace_view(await member_of(workspace_id, me, r))


@router.get("/{workspace_id}/members", summary="Who is in a workspace")
async def members(workspace_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    return [member_view(m) for m in await r.members(ws.id)]


class RoleBody(BaseModel):
    role: InviteRole


@router.patch("/{workspace_id}/members/{user_id}", summary="Make a member an admin, or an admin a member (owner)")
async def change_role(workspace_id: str, user_id: str, body: RoleBody, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    if ws.role != "owner":
        raise KohdaError(403, "forbidden", "Only the workspace's owner can change roles.")
    target = next((m for m in await r.members(ws.id) if m.user.id == user_id), None)
    if not target:
        raise KohdaError(404, "not_found", "That person isn't in this workspace.")
    if target.role == "owner":
        raise KohdaError(409, "owner", "The owner's role can't be changed.")
    await r.set_role(ws.id, user_id, body.role)
    return [member_view(m) for m in await r.members(ws.id)]


@router.delete("/{workspace_id}/members/{user_id}", status_code=204, summary="Remove someone, or leave")
async def remove_member(workspace_id: str, user_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    target = next((m for m in await r.members(ws.id) if m.user.id == user_id), None)
    if not target:
        raise KohdaError(404, "not_found", "That person isn't in this workspace.")
    if target.role == "owner":
        raise KohdaError(409, "owner", "The owner can't leave or be removed from their workspace.")
    leaving = user_id == me.id
    allowed = leaving or ws.role == "owner" or (ws.role == "admin" and target.role == "member")
    if not allowed:
        raise KohdaError(403, "forbidden", "You can't remove this person.")
    await r.remove_member(ws.id, user_id)
    await sequences.member_left(ws.id, user_id)  # their follow-up emails stop
    await agents.member_left(ws.id, user_id)  # their private agents go; shared ones stay


async def workspace_settings(r, workspace_id: str) -> WorkspaceSettings:
    return WorkspaceSettings(**await r.workspace_settings(workspace_id))


@router.get("/{workspace_id}/settings", summary="The workspace's Kohda settings")
async def read_settings(workspace_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    return (await workspace_settings(r, ws.id)).model_dump()


@router.put("/{workspace_id}/settings", summary="Change the workspace's Kohda settings (owner or admin)")
async def save_settings(workspace_id: str, body: WorkspaceSettings, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can change its settings.")
    await r.save_workspace_settings(ws.id, body.model_dump())
    return body.model_dump()

