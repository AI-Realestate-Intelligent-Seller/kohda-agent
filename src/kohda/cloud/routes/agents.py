"""Agents: the Agents page (agents/service.py has the rules; the chat makes and changes them through agents/chat.py).

  GET    /workspaces/{id}/agents                      the person's own and the shared ones, the tools, the ready-made ones
  POST   /workspaces/{id}/agents                      create (private)  · POST …/agents/ready/{key}  add a ready-made one
  GET    /workspaces/{id}/agents/{aid}                · PUT (a new version) · DELETE
  GET    /workspaces/{id}/agents/{aid}/versions       · POST …/versions/{n}/restore
  PUT    /workspaces/{id}/agents/{aid}/shared         share with the workspace, or stop (owner or admin)

From an app's chat panel the same addresses serve that app's own AI agents: its admins manage them, its people see the ones
that are on for everyone (without their instructions)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints

from kohda.agents import service
from kohda.agents.models import TOOLS, Agent, Draft
from kohda.agents.ready import READY
from kohda.api.tracing import TracedRoute
from kohda.cloud.models import User
from kohda.cloud.security import Me, Repo, coder_of, member_of
from kohda.core.errors import KohdaError

router = APIRouter(prefix="/workspaces/{workspace_id}/agents", tags=["Agents"], route_class=TracedRoute)


class AgentBody(BaseModel):
    name: Annotated[str, StringConstraints(max_length=500)]
    useFor: Annotated[str, StringConstraints(max_length=1000)]
    instructions: Annotated[str, StringConstraints(max_length=20_000)]
    tools: list[Annotated[str, StringConstraints(max_length=40)]] = Field(default_factory=list, max_length=40)

    def draft(self) -> Draft:
        return service.clean(self.name, self.useFor, self.instructions, self.tools)


class EditBody(AgentBody):
    version: int  # the version it was changed from: a newer one means someone else saved


class RestoreBody(BaseModel):
    version: int


class SharedBody(BaseModel):
    shared: bool


async def _person(workspace_id: str, me: User, r: Repo) -> service.Person:
    ws = await member_of(workspace_id, me, r, panel=True)
    if me.panel_project:
        return service.Person(ws.id, me.id, me.name, f"app:{me.app_role}", me.panel_project)
    return service.Person(ws.id, me.id, me.name, ws.role)


async def _from_kohda(p: service.Person, me: User, r: Repo) -> dict[str, Agent]:
    """An app's admin who also owns or runs the workspace in Kohda: the agents they have there, to add to the app."""
    if not (p.project and p.manager and (own := await coder_of(p.workspace_id, me, r))):
        return {}
    return {a.id: a for a in await service.visible(service.Person(p.workspace_id, own.user.id, own.user.name, own.role))}


def _draft(d: Draft) -> dict:
    return {"name": d.name, "useFor": d.use_for, "instructions": d.instructions, "tools": list(d.tools)}


def _view(a: Agent, p: service.Person) -> dict:
    draft = _draft(a.draft)
    if p.project and not p.manager:
        draft["instructions"] = ""  # the app's people use it; how it works is the admins'
    return {"id": a.id, **draft, "shared": a.shared, "mine": a.created_by == p.id, "creator": a.creator,
            "version": a.version, "updatedAt": a.updated_at.isoformat(),
            "canEdit": service.can_edit(a, p), "canShare": service.can_share(a, p)}


@router.get("", summary="The agents this person can use")
async def list_agents(workspace_id: str, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    agents = await service.visible(p)
    names = {a.name for a in agents}
    manage = p.manager or not p.project
    return {"agents": [_view(a, p) for a in agents], "canManage": manage,
            "tools": [{"id": k, "label": v} for k, v in TOOLS.items()],
            "ready": [*({"key": a.id, "fromKohda": True, **_draft(a.draft)} for a in (await _from_kohda(p, me, r)).values() if a.name not in names),
                      *({"key": k, **_draft(d)} for k, d in READY.items() if not p.project or d.name not in names)] if manage else []}


@router.post("", status_code=201, summary="Create an agent (private)")
async def create(workspace_id: str, body: AgentBody, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    return _view(await service.create(p, body.draft()), p)


@router.post("/ready/{key}", status_code=201, summary="Add a ready-made agent as the person's own")
async def add_ready(workspace_id: str, key: str, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    if key in READY:
        draft = READY[key]
    elif found := (await _from_kohda(p, me, r)).get(key):
        draft = found.draft
    else:
        raise KohdaError(404, "not_found", "No such ready-made agent.")
    return _view(await service.create(p, draft), p)


@router.get("/{agent_id}", summary="One agent")
async def read(workspace_id: str, agent_id: str, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    return _view(await service.find(p, agent_id), p)


@router.put("/{agent_id}", summary="Change an agent (keeps the old version)")
async def edit(workspace_id: str, agent_id: str, body: EditBody, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    return _view(await service.edit(p, agent_id, body.draft(), body.version), p)


@router.delete("/{agent_id}", status_code=204, summary="Delete an agent")
async def delete(workspace_id: str, agent_id: str, me: Me, r: Repo):
    await service.delete(await _person(workspace_id, me, r), agent_id)


@router.get("/{agent_id}/versions", summary="An agent's versions, newest first")
async def versions(workspace_id: str, agent_id: str, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    return [{"version": v.version, **_draft(v.draft), "savedBy": v.saved_by, "createdAt": v.created_at.isoformat()}
            for v in await service.versions(p, agent_id)]


@router.post("/{agent_id}/versions/{version}/restore", summary="Go back to an old version (saved as a new one)")
async def restore(workspace_id: str, agent_id: str, version: int, body: RestoreBody, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    return _view(await service.restore(p, agent_id, version, body.version), p)


@router.put("/{agent_id}/shared", summary="Share with the workspace, or stop (owner or admin)")
async def share(workspace_id: str, agent_id: str, body: SharedBody, me: Me, r: Repo):
    p = await _person(workspace_id, me, r)
    agent = await service.share(p, agent_id, body.shared)
    return _view(agent, p)
