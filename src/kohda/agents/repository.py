"""Where agents are kept: Postgres (cloud.agents, agent_versions, agent_threads) or memory. Who may do what is decided
in service.py; every read here is limited to one workspace."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Protocol

from kohda.agents.models import Agent, Draft, Version
from kohda.cloud.models import new_id, now


class AgentRepo(Protocol):
    async def visible(self, workspace_id: str, user_id: str, project_id: str | None = None, everything: bool = False) -> list[Agent]: ...
    async def get(self, workspace_id: str, agent_id: str, deleted: bool = False) -> Agent | None: ...
    async def add(self, workspace_id: str, user_id: str, user_name: str, draft: Draft, project_id: str | None = None, shared: bool = False) -> Agent: ...
    async def save(self, agent: Agent, draft: Draft, user_id: str, user_name: str) -> bool: ...
    async def versions(self, agent_id: str) -> list[Version]: ...
    async def set_shared(self, agent_id: str, shared: bool) -> None: ...
    async def delete(self, agent_id: str) -> None: ...
    async def count_shared(self, workspace_id: str, project_id: str | None = None) -> int: ...
    async def member_left(self, workspace_id: str, user_id: str) -> None: ...
    async def link_thread(self, thread_id: str, agent_id: str) -> None: ...
    async def thread_agent(self, thread_id: str) -> str | None: ...


def _draft(row: dict) -> Draft:
    return Draft(row["name"], row["use_for"], row["instructions"], tuple(row["tools"]))


def _agent(row: dict) -> Agent:
    return Agent(id=row["id"], workspace_id=row["workspace_id"], created_by=row["created_by"], creator=row["creator"] or "",
                 draft=_draft(row), shared=row["shared"], version=row["version"], created_at=row["created_at"],
                 updated_at=row["updated_at"], project_id=row["project_id"])


_SELECT = "select a.*, u.name as creator from cloud.agents a left join cloud.users u on u.id = a.created_by"
_ADD_VERSION = ("insert into cloud.agent_versions (agent_id, version, name, use_for, instructions, tools, saved_by)"
                " values (%s, %s, %s, %s, %s, %s::jsonb, %s)")


class PostgresAgentRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def visible(self, workspace_id: str, user_id: str, project_id: str | None = None, everything: bool = False) -> list[Agent]:
        rows = await self._all(f"{_SELECT} where a.workspace_id = %s and a.project_id is not distinct from %s::text and a.deleted_at is null"
                               " and (a.shared or a.created_by = %s or %s) order by lower(a.name), a.id",
                               workspace_id, project_id, user_id, everything)
        return [_agent(r) for r in rows]

    async def get(self, workspace_id: str, agent_id: str, deleted: bool = False) -> Agent | None:
        rows = await self._all(f"{_SELECT} where a.workspace_id = %s and a.id = %s" + ("" if deleted else " and a.deleted_at is null"),
                               workspace_id, agent_id)
        return _agent(rows[0]) if rows else None

    async def add(self, workspace_id: str, user_id: str, user_name: str, draft: Draft, project_id: str | None = None,
                  shared: bool = False) -> Agent:
        agent_id, tools = new_id("agt"), json.dumps(list(draft.tools))
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("insert into cloud.agents (id, workspace_id, created_by, name, use_for, instructions, tools, project_id, shared)"
                               " values (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)",
                               (agent_id, workspace_id, user_id, draft.name, draft.use_for, draft.instructions, tools, project_id, shared))
            await conn.execute(_ADD_VERSION, (agent_id, 1, draft.name, draft.use_for, draft.instructions, tools, user_id))
        made = await self.get(workspace_id, agent_id)
        assert made
        return made

    async def save(self, agent: Agent, draft: Draft, user_id: str, user_name: str) -> bool:
        """The next version, unless someone saved since `agent` was read (then False)."""
        tools = json.dumps(list(draft.tools))
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute("update cloud.agents set name = %s, use_for = %s, instructions = %s, tools = %s::jsonb,"
                                     " version = version + 1, updated_at = now()"
                                     " where id = %s and version = %s and deleted_at is null returning version",
                                     (draft.name, draft.use_for, draft.instructions, tools, agent.id, agent.version))
            row = await cur.fetchone()
            if not row:
                return False
            await conn.execute(_ADD_VERSION, (agent.id, row["version"], draft.name, draft.use_for, draft.instructions, tools, user_id))
        return True

    async def versions(self, agent_id: str) -> list[Version]:
        rows = await self._all("select v.*, u.name as saver from cloud.agent_versions v left join cloud.users u on u.id = v.saved_by"
                               " where v.agent_id = %s order by v.version desc", agent_id)
        return [Version(r["version"], _draft(r), r["saver"] or "", r["created_at"]) for r in rows]

    async def set_shared(self, agent_id: str, shared: bool) -> None:
        await self._all("update cloud.agents set shared = %s, updated_at = now() where id = %s", shared, agent_id)

    async def delete(self, agent_id: str) -> None:
        await self._all("update cloud.agents set deleted_at = now() where id = %s", agent_id)

    async def count_shared(self, workspace_id: str, project_id: str | None = None) -> int:
        rows = await self._all("select count(*) as n from cloud.agents where workspace_id = %s and project_id is not distinct from %s::text"
                               " and shared and deleted_at is null", workspace_id, project_id)
        return int(rows[0]["n"])

    async def member_left(self, workspace_id: str, user_id: str) -> None:
        await self._all("update cloud.agents set deleted_at = now() where workspace_id = %s and created_by = %s"
                        " and not shared and deleted_at is null", workspace_id, user_id)

    async def link_thread(self, thread_id: str, agent_id: str) -> None:
        await self._all("insert into cloud.agent_threads (thread_id, agent_id) values (%s, %s) on conflict (thread_id) do nothing",
                        thread_id, agent_id)

    async def thread_agent(self, thread_id: str) -> str | None:
        rows = await self._all("select agent_id from cloud.agent_threads where thread_id = %s", thread_id)
        return rows[0]["agent_id"] if rows else None


class MemoryAgentRepo:
    """Tests and quick local runs."""

    def __init__(self) -> None:
        self.agents: dict[str, Agent] = {}
        self.gone: set[str] = set()
        self.saved: dict[str, list[Version]] = {}
        self.threads: dict[str, str] = {}

    async def visible(self, workspace_id: str, user_id: str, project_id: str | None = None, everything: bool = False) -> list[Agent]:
        found = [a for a in self.agents.values() if a.workspace_id == workspace_id and a.project_id == project_id and a.id not in self.gone
                 and (a.shared or a.created_by == user_id or everything)]
        return sorted(found, key=lambda a: (a.name.lower(), a.id))

    async def get(self, workspace_id: str, agent_id: str, deleted: bool = False) -> Agent | None:
        a = self.agents.get(agent_id)
        return a if a and a.workspace_id == workspace_id and (deleted or a.id not in self.gone) else None

    async def add(self, workspace_id: str, user_id: str, user_name: str, draft: Draft, project_id: str | None = None,
                  shared: bool = False) -> Agent:
        a = Agent(new_id("agt"), workspace_id, user_id, user_name, draft, shared, 1, now(), now(), project_id)
        self.agents[a.id] = a
        self.saved[a.id] = [Version(1, draft, user_name, now())]
        return a

    async def save(self, agent: Agent, draft: Draft, user_id: str, user_name: str) -> bool:
        current = self.agents[agent.id]
        if agent.id in self.gone or current.version != agent.version:
            return False
        self.agents[agent.id] = replace(current, draft=draft, version=current.version + 1, updated_at=now())
        self.saved[agent.id].insert(0, Version(current.version + 1, draft, user_name, now()))
        return True

    async def versions(self, agent_id: str) -> list[Version]:
        return list(self.saved.get(agent_id, []))

    async def set_shared(self, agent_id: str, shared: bool) -> None:
        self.agents[agent_id] = replace(self.agents[agent_id], shared=shared, updated_at=now())

    async def delete(self, agent_id: str) -> None:
        self.gone.add(agent_id)

    async def count_shared(self, workspace_id: str, project_id: str | None = None) -> int:
        return sum(a.shared and a.workspace_id == workspace_id and a.project_id == project_id and a.id not in self.gone for a in self.agents.values())

    async def member_left(self, workspace_id: str, user_id: str) -> None:
        self.gone |= {a.id for a in self.agents.values() if a.workspace_id == workspace_id and a.created_by == user_id and not a.shared}

    async def link_thread(self, thread_id: str, agent_id: str) -> None:
        self.threads.setdefault(thread_id, agent_id)

    async def thread_agent(self, thread_id: str) -> str | None:
        return self.threads.get(thread_id)
