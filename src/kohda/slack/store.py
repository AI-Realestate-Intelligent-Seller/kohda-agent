"""Where the Slack bot keeps its workspaces and threads: Postgres (cloud.slack_*) or memory. Bot tokens are encrypted
with pgcrypto and KOHDA_TOKEN_KEY, like people's connections; they never leave Kohda's server."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

import psycopg

from kohda.cloud.models import new_id, now


@dataclass(frozen=True)
class Team:
    """A Slack workspace the bot was added to, and the Kohda workspace it answers for."""

    team_id: str
    workspace_id: str
    team_name: str = ""
    bot_user_id: str | None = None
    scopes: str = ""
    installed_by: str | None = None
    welcomed: int | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class Thread:
    """A Slack thread the bot talks in, and the Kohda chat behind it."""

    id: str
    team_id: str | None
    channel: str
    thread_ts: str
    workspace_id: str
    user_id: str
    slack_user: str
    kohda_thread_id: str | None = None


class SlackRepo(Protocol):
    async def save_team(self, team: Team, token: str, key: str) -> None: ...
    async def team(self, team_id: str) -> Team | None: ...
    async def token(self, team_id: str, key: str) -> str | None: ...
    async def teams(self, workspace_id: str) -> list[Team]: ...
    async def all_teams(self) -> list[Team]: ...
    async def remove_team(self, team_id: str) -> bool: ...
    async def set_welcomed(self, team_id: str, count: int) -> None: ...
    async def thread(self, channel: str, thread_ts: str) -> Thread | None: ...
    async def thread_by_id(self, thread_id: str) -> Thread | None: ...
    async def add_thread(self, thread: Thread) -> Thread | None: ...
    async def set_chat(self, thread_id: str, kohda_thread_id: str | None) -> None: ...


TEAM = "team_id, workspace_id, team_name, bot_user_id, scopes, installed_by, welcomed, created_at"
THREAD = "id, team_id, channel, thread_ts, workspace_id, user_id, slack_user, kohda_thread_id"


def new_thread(team_id: str | None, channel: str, thread_ts: str, workspace_id: str, user_id: str, slack_user: str) -> Thread:
    return Thread(new_id("slt"), team_id, channel, thread_ts, workspace_id, user_id, slack_user)


class PostgresSlackRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def save_team(self, team: Team, token: str, key: str) -> None:
        await self._all(
            "insert into cloud.slack_workspaces (team_id, workspace_id, team_name, bot_token, bot_user_id, scopes,"
            " installed_by) values (%s, %s, %s, extensions.pgp_sym_encrypt(%s, %s), %s, %s, %s)"
            " on conflict (team_id) do update set workspace_id = excluded.workspace_id, team_name = excluded.team_name,"
            " bot_token = excluded.bot_token, bot_user_id = excluded.bot_user_id, scopes = excluded.scopes,"
            " installed_by = excluded.installed_by, updated_at = now()",
            team.team_id, team.workspace_id, team.team_name, token, key, team.bot_user_id, team.scopes, team.installed_by)

    async def team(self, team_id: str) -> Team | None:
        rows = await self._all(f"select {TEAM} from cloud.slack_workspaces where team_id = %s", team_id)
        return Team(**rows[0]) if rows else None

    async def token(self, team_id: str, key: str) -> str | None:
        try:
            rows = await self._all("select extensions.pgp_sym_decrypt(bot_token, %s) as token from cloud.slack_workspaces"
                                   " where team_id = %s", key, team_id)
        except psycopg.Error:  # a token saved with another KOHDA_TOKEN_KEY: the bot has to be added again
            return None
        return rows[0]["token"] if rows else None

    async def teams(self, workspace_id: str) -> list[Team]:
        rows = await self._all(f"select {TEAM} from cloud.slack_workspaces where workspace_id = %s order by created_at",
                               workspace_id)
        return [Team(**r) for r in rows]

    async def all_teams(self) -> list[Team]:
        return [Team(**r) for r in await self._all(f"select {TEAM} from cloud.slack_workspaces order by created_at")]

    async def remove_team(self, team_id: str) -> bool:
        return bool(await self._all("delete from cloud.slack_workspaces where team_id = %s returning team_id", team_id))

    async def set_welcomed(self, team_id: str, count: int) -> None:
        await self._all("update cloud.slack_workspaces set welcomed = %s, updated_at = now() where team_id = %s",
                        count, team_id)

    async def thread(self, channel: str, thread_ts: str) -> Thread | None:
        rows = await self._all(f"select {THREAD} from cloud.slack_threads where channel = %s and thread_ts = %s",
                               channel, thread_ts)
        return Thread(**rows[0]) if rows else None

    async def thread_by_id(self, thread_id: str) -> Thread | None:
        rows = await self._all(f"select {THREAD} from cloud.slack_threads where id = %s", thread_id)
        return Thread(**rows[0]) if rows else None

    async def add_thread(self, thread: Thread) -> Thread | None:
        rows = await self._all(
            f"insert into cloud.slack_threads ({THREAD}) values (%s, %s, %s, %s, %s, %s, %s, %s)"
            f" on conflict (channel, thread_ts) do nothing returning {THREAD}",
            thread.id, thread.team_id, thread.channel, thread.thread_ts, thread.workspace_id, thread.user_id,
            thread.slack_user, thread.kohda_thread_id)
        return Thread(**rows[0]) if rows else None

    async def set_chat(self, thread_id: str, kohda_thread_id: str | None) -> None:
        await self._all("update cloud.slack_threads set kohda_thread_id = %s, updated_at = now() where id = %s",
                        kohda_thread_id, thread_id)


class MemorySlackRepo:
    def __init__(self) -> None:
        self.teams_: dict[str, tuple[Team, str]] = {}
        self.threads: dict[str, Thread] = {}

    async def save_team(self, team: Team, token: str, key: str) -> None:
        old = self.teams_.get(team.team_id)
        self.teams_[team.team_id] = (replace(team, created_at=old[0].created_at if old else now()), token)

    async def team(self, team_id: str) -> Team | None:
        return self.teams_[team_id][0] if team_id in self.teams_ else None

    async def token(self, team_id: str, key: str) -> str | None:
        return self.teams_[team_id][1] if team_id in self.teams_ else None

    async def teams(self, workspace_id: str) -> list[Team]:
        return [t for t, _ in self.teams_.values() if t.workspace_id == workspace_id]

    async def all_teams(self) -> list[Team]:
        return [t for t, _ in self.teams_.values()]

    async def remove_team(self, team_id: str) -> bool:
        return self.teams_.pop(team_id, None) is not None

    async def set_welcomed(self, team_id: str, count: int) -> None:
        if team_id in self.teams_:
            team, token = self.teams_[team_id]
            self.teams_[team_id] = (replace(team, welcomed=count), token)

    async def thread(self, channel: str, thread_ts: str) -> Thread | None:
        return next((t for t in self.threads.values() if t.channel == channel and t.thread_ts == thread_ts), None)

    async def thread_by_id(self, thread_id: str) -> Thread | None:
        return self.threads.get(thread_id)

    async def add_thread(self, thread: Thread) -> Thread | None:
        if await self.thread(thread.channel, thread.thread_ts):
            return None
        self.threads[thread.id] = thread
        return thread

    async def set_chat(self, thread_id: str, kohda_thread_id: str | None) -> None:
        if thread_id in self.threads:
            self.threads[thread_id] = replace(self.threads[thread_id], kohda_thread_id=kohda_thread_id)
