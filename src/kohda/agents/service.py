"""The rules for agents: who may see, change, share and delete one, and what it may hold. The Agents page
(cloud/routes/agents.py) and the chat (chat.py) both come through here.

A private agent is its creator's alone. A shared one is used by everyone in the workspace, and changed by owners and
admins.

Inside an app (its chat panel) the agents are that app's own: the app's admins make and manage them, and its people use the
ones that are on for everyone. An agent there starts on; switched off, only the admins see it. The workspace's agents never
show in an app."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kohda.agents.models import (
    MAX_INSTRUCTIONS,
    MAX_NAME,
    MAX_PRIVATE,
    MAX_SHARED,
    MAX_USE_FOR,
    TOOLS,
    Agent,
    Draft,
    Version,
)
from kohda.agents.repository import AgentRepo
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError

ADMINS_ONLY = "Only the app's admins can make or change AI agents."
_repo: AgentRepo | None = None
_cloud: Any = None  # the workspaces' repository: is an agent's creator still a member?


def use(repo: AgentRepo | None, cloud: Any = None) -> None:
    global _repo, _cloud
    _repo, _cloud = repo, cloud


def ready() -> bool:
    return _repo is not None


def repo() -> AgentRepo:
    if not _repo:
        raise KohdaError(501, "not_available", "Agents aren't available on this Kohda.")
    return _repo


@dataclass(frozen=True)
class Person:
    """Who is asking, in one workspace."""

    workspace_id: str
    id: str
    name: str
    role: str
    project: str | None = None  # in an app's chat panel: the app's project, and role is "app:<their role there>"

    @property
    def manager(self) -> bool:
        return self.role.removeprefix("app:") in ("owner", "admin") if self.project else self.role in ("owner", "admin")


def person(caller: Caller) -> Person:
    ws, _, user = caller.id.partition(":")
    return Person(ws, user, caller.name, caller.role, caller.panel_project or None)


def can_see(agent: Agent, p: Person) -> bool:
    return (agent.workspace_id == p.workspace_id and agent.project_id == p.project
            and (agent.shared or (p.manager if p.project else agent.created_by == p.id)))


def can_edit(agent: Agent, p: Person) -> bool:
    return p.manager if agent.shared or p.project else agent.created_by == p.id


def can_share(agent: Agent, p: Person) -> bool:
    return p.manager and can_see(agent, p)


def clean(name: str, use_for: str, instructions: str, tools: list[str] | tuple[str, ...]) -> Draft:
    draft = Draft(" ".join(name.split()), " ".join(use_for.split()), instructions.strip(),
                  tuple(t for t in TOOLS if t in tools))
    for label, value, most in (("name", draft.name, MAX_NAME), ("'Use for' line", draft.use_for, MAX_USE_FOR),
                               ("instructions", draft.instructions, MAX_INSTRUCTIONS)):
        if not value:
            raise KohdaError(400, "bad_request", f"The agent needs its {label}.")
        if len(value) > most:
            raise KohdaError(400, "bad_request", f"The agent's {label} can have up to {most:,} characters (now {len(value):,}).")
    if unknown := [t for t in tools if t not in TOOLS]:
        raise KohdaError(400, "bad_request", f"No such tool: {', '.join(map(str, unknown))[:200]}.")
    return draft


async def visible(p: Person) -> list[Agent]:
    return [a for a in await repo().visible(p.workspace_id, p.id, p.project, bool(p.project) and p.manager) if can_see(a, p)]


async def find(p: Person, agent_id: str) -> Agent:
    found = await repo().get(p.workspace_id, agent_id)
    if not found or not can_see(found, p):
        raise KohdaError(404, "not_found", "No such agent.")
    return found


async def editable(p: Person, agent_id: str) -> Agent:
    found = await find(p, agent_id)
    if not can_edit(found, p):
        raise KohdaError(403, "forbidden", ADMINS_ONLY if p.project else "Only the workspace's owner or admins can change a shared agent.")
    return found


async def room(p: Person) -> None:
    if p.project:
        if not p.manager:
            raise KohdaError(403, "forbidden", ADMINS_ONLY)
        if len(await visible(p)) >= MAX_SHARED:
            raise KohdaError(409, "too_many", f"An app can have up to {MAX_SHARED} AI agents. Delete one first.")
        return
    mine = [a for a in await visible(p) if not a.shared and a.created_by == p.id]
    if len(mine) >= MAX_PRIVATE:
        raise KohdaError(409, "too_many", f"You can have up to {MAX_PRIVATE} private agents. Delete one first.")


async def create(p: Person, draft: Draft) -> Agent:
    await room(p)
    return await repo().add(p.workspace_id, p.id, p.name, draft, p.project, shared=bool(p.project))


async def edit(p: Person, agent_id: str, draft: Draft, from_version: int) -> Agent:
    agent = await editable(p, agent_id)
    if agent.version != from_version or not await repo().save(agent, draft, p.id, p.name):
        raise KohdaError(409, "changed", "Someone changed this agent in the meantime. Look at it again, then save your change.")
    return await find(p, agent_id)


async def versions(p: Person, agent_id: str) -> list[Version]:
    return await repo().versions((await editable(p, agent_id)).id)


async def restore(p: Person, agent_id: str, version: int, from_version: int) -> Agent:
    old = next((v for v in await versions(p, agent_id) if v.version == version), None)
    if not old:
        raise KohdaError(404, "not_found", "No such version.")
    return await edit(p, agent_id, old.draft, from_version)


async def share(p: Person, agent_id: str, shared: bool) -> Agent:
    agent = await find(p, agent_id)
    if not can_share(agent, p):
        raise KohdaError(403, "forbidden", ADMINS_ONLY if p.project else "Only the workspace's owner or admins can share agents.")
    if agent.shared == shared:
        return agent
    if shared and await repo().count_shared(p.workspace_id, p.project) >= MAX_SHARED:
        raise KohdaError(409, "too_many", f"A workspace can share up to {MAX_SHARED} agents.")
    if not shared and not p.project and not await _creator_here(agent):
        raise KohdaError(409, "creator_left", "The person who made this agent has left, so it can't become private again. You can delete it.")
    await repo().set_shared(agent.id, shared)
    return await repo().get(p.workspace_id, agent.id) or agent


async def _creator_here(agent: Agent) -> bool:
    return bool(agent.created_by and await _cloud.workspace(agent.workspace_id, agent.created_by))


async def delete(p: Person, agent_id: str) -> None:
    await repo().delete((await editable(p, agent_id)).id)


async def member_left(workspace_id: str, user_id: str) -> None:
    if _repo:
        await _repo.member_left(workspace_id, user_id)


async def of_thread(p: Person, thread_id: str) -> tuple[Agent, bool] | None:
    """The agent a chat was started with, and whether this person can still use it."""
    if not _repo or not (agent_id := await _repo.thread_agent(thread_id)):
        return None
    if not (agent := await _repo.get(p.workspace_id, agent_id, deleted=True)):
        return None
    current = await _repo.get(p.workspace_id, agent_id)
    return agent, bool(current and can_see(current, p))
