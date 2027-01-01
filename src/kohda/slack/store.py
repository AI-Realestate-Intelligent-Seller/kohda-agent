"""Where the Slack bot keeps its workspaces, threads and live task cards: Postgres (cloud.slack_*) or memory. Bot tokens are encrypted
with pgcrypto and KOHDA_TOKEN_KEY, like people's connections; they never leave Kohda's server."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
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
    project_id: str | None = None  # an app's project: the bot answers that app's users, as in its chat panel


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


@dataclass(frozen=True)
class Card:
    """A coding task's live card in a Slack thread (slack/cards.py)."""

    task_id: str
    slack_thread_id: str
    project_id: str
    ts: str
    status: str
    note: str = ""
    updated_at: datetime | None = None  # when the status last changed


class SlackRepo(Protocol):
    async def save_team(self, team: Team, token: str, key: str) -> None: ...
    async def team(self, team_id: str) -> Team | None: ...
    async def token(self, team_id: str, key: str) -> str | None: ...
    async def teams(self, workspace_id: str) -> list[Team]: ...
    async def all_teams(self) -> list[Team]: ...
    async def remove_team(self, team_id: str) -> bool: ...
    async def set_welcomed(self, team_id: str, count: int) -> None: ...
    async def link_person(self, team_id: str, slack_user: str, user_id: str, email: str) -> None: ...
    async def unlink_person(self, user_id: str) -> None: ...
    async def linked_email(self, team_id: str, slack_user: str) -> str | None: ...
    async def linked_slack_user(self, team_id: str, email: str) -> str | None: ...
    async def thread(self, channel: str, thread_ts: str, slack_user: str) -> Thread | None: ...
    async def thread_by_id(self, thread_id: str) -> Thread | None: ...
    async def add_thread(self, thread: Thread) -> Thread | None: ...
    async def set_chat(self, thread_id: str, kohda_thread_id: str | None) -> None: ...
    async def card(self, task_id: str, slack_thread_id: str) -> Card | None: ...
    async def cards(self, hours: float) -> list[Card]: ...
    async def save_card(self, card: Card, owner: str) -> None: ...
    async def claim_card(self, card: Card, owner: str, stale: float, force: bool = False) -> bool: ...
    async def release_cards(self, owner: str) -> None: ...
    async def remove_card(self, card: Card) -> None: ...


TEAM = "team_id, workspace_id, team_name, bot_user_id, scopes, installed_by, welcomed, created_at, project_id"
CARD = "task_id, slack_thread_id, project_id, ts, status, note, updated_at"
THREAD = "id, team_id, channel, thread_ts, workspace_id, user_id, slack_user, kohda_thread_id"
# One row per person in a Slack thread. The table allows one row per (channel, thread_ts), so whoever joins a thread someone
# else started is kept as "<ts>:<their Slack id>"; that part is cut off again when the row is read.
READ_THREAD = THREAD.replace("thread_ts", "split_part(thread_ts, ':', 1) as thread_ts")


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
            " installed_by, project_id) values (%s, %s, %s, extensions.pgp_sym_encrypt(%s, %s), %s, %s, %s, %s)"
            " on conflict (team_id) do update set workspace_id = excluded.workspace_id, team_name = excluded.team_name,"
            " bot_token = excluded.bot_token, bot_user_id = excluded.bot_user_id, scopes = excluded.scopes,"
            " installed_by = excluded.installed_by, project_id = excluded.project_id, updated_at = now()",
            team.team_id, team.workspace_id, team.team_name, token, key, team.bot_user_id, team.scopes, team.installed_by,
            team.project_id)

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

    async def link_person(self, team_id: str, slack_user: str, user_id: str, email: str) -> None:
        """This Slack account is theirs: their only one there, and nobody else's."""
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("delete from cloud.slack_people where user_id = %s and slack_user <> %s", (user_id, slack_user))
            await conn.execute("insert into cloud.slack_people (team_id, slack_user, user_id) values (%s, %s, %s)"
                               " on conflict (team_id, slack_user) do update set user_id = excluded.user_id, created_at = now()",
                               (team_id, slack_user, user_id))

    async def unlink_person(self, user_id: str) -> None:
        await self._all("delete from cloud.slack_people where user_id = %s", user_id)

    async def _linked(self, sql: str, *args: Any) -> list[dict]:
        try:
            return await self._all(sql, *args)
        except psycopg.errors.UndefinedTable:  # 0024 isn't applied yet: people are known by their Slack email, as before
            return []

    async def linked_email(self, team_id: str, slack_user: str) -> str | None:
        rows = await self._linked("select lower(u.email) as email from cloud.slack_people p join cloud.users u on u.id = p.user_id"
                                  " where p.team_id = %s and p.slack_user = %s", team_id, slack_user)
        return rows[0]["email"] if rows else None

    async def linked_slack_user(self, team_id: str, email: str) -> str | None:
        rows = await self._linked("select p.slack_user from cloud.slack_people p join cloud.users u on u.id = p.user_id"
                                  " where p.team_id = %s and lower(u.email) = lower(%s) limit 1", team_id, email)
        return rows[0]["slack_user"] if rows else None

    async def thread(self, channel: str, thread_ts: str, slack_user: str) -> Thread | None:
        rows = await self._all(f"select {READ_THREAD} from cloud.slack_threads where channel = %s and thread_ts in (%s, %s) and slack_user = %s",
                               channel, thread_ts, f"{thread_ts}:{slack_user}", slack_user)
        return Thread(**rows[0]) if rows else None

    async def thread_by_id(self, thread_id: str) -> Thread | None:
        rows = await self._all(f"select {READ_THREAD} from cloud.slack_threads where id = %s", thread_id)
        return Thread(**rows[0]) if rows else None

    async def add_thread(self, thread: Thread) -> Thread | None:
        for key in (thread.thread_ts, f"{thread.thread_ts}:{thread.slack_user}"):
            rows = await self._all(
                f"insert into cloud.slack_threads ({THREAD}) values (%s, %s, %s, %s, %s, %s, %s, %s)"
                f" on conflict (channel, thread_ts) do nothing returning {READ_THREAD}",
                thread.id, thread.team_id, thread.channel, key, thread.workspace_id, thread.user_id,
                thread.slack_user, thread.kohda_thread_id)
            if rows:
                return Thread(**rows[0])
            if await self.thread(thread.channel, thread.thread_ts, thread.slack_user):
                return None  # theirs is there already
        return None

    async def set_chat(self, thread_id: str, kohda_thread_id: str | None) -> None:
        await self._all("update cloud.slack_threads set kohda_thread_id = %s, updated_at = now() where id = %s",
                        kohda_thread_id, thread_id)

    async def card(self, task_id: str, slack_thread_id: str) -> Card | None:
        rows = await self._all(f"select {CARD} from cloud.slack_task_cards where task_id = %s and slack_thread_id = %s",
                               task_id, slack_thread_id)
        return Card(**rows[0]) if rows else None

    async def cards(self, hours: float) -> list[Card]:
        """The cards whose task moved in the last `hours`."""
        return [Card(**r) for r in await self._all(
            f"select {CARD} from cloud.slack_task_cards where updated_at > now() - make_interval(secs => %s)", hours * 3600)]

    async def save_card(self, card: Card, owner: str) -> None:
        await self._all(
            "insert into cloud.slack_task_cards as c (task_id, slack_thread_id, project_id, ts, status, note, claimed_by, beat)"
            " values (%s, %s, %s, %s, %s, %s, %s, now()) on conflict (task_id, slack_thread_id) do update set"
            " ts = excluded.ts, status = excluded.status, note = excluded.note, claimed_by = excluded.claimed_by, beat = now(),"
            " updated_at = case when c.status = excluded.status then c.updated_at else now() end",
            card.task_id, card.slack_thread_id, card.project_id, card.ts, card.status, card.note, owner)

    async def claim_card(self, card: Card, owner: str, stale: float, force: bool = False) -> bool:
        """This server updates the card from now on, unless another one did in the last `stale` seconds."""
        return bool(await self._all(
            "update cloud.slack_task_cards set claimed_by = %s, beat = now() where task_id = %s and slack_thread_id = %s and"
            " (%s or claimed_by is null or claimed_by = %s or beat < now() - make_interval(secs => %s)) returning task_id",
            owner, card.task_id, card.slack_thread_id, force, owner, stale))

    async def release_cards(self, owner: str) -> None:
        await self._all("update cloud.slack_task_cards set claimed_by = null where claimed_by = %s", owner)

    async def remove_card(self, card: Card) -> None:
        await self._all("delete from cloud.slack_task_cards where task_id = %s and slack_thread_id = %s",
                        card.task_id, card.slack_thread_id)


class MemorySlackRepo:
    def __init__(self) -> None:
        self.teams_: dict[str, tuple[Team, str]] = {}
        self.people: dict[tuple[str, str], tuple[str, str]] = {}  # (team, slack user) -> (user id, email)
        self.threads: dict[str, Thread] = {}
        self.cards_: dict[tuple[str, str], Card] = {}
        self.claims: dict[tuple[str, str], tuple[str, datetime]] = {}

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

    async def link_person(self, team_id: str, slack_user: str, user_id: str, email: str) -> None:
        await self.unlink_person(user_id)
        self.people[(team_id, slack_user)] = (user_id, email.lower())

    async def unlink_person(self, user_id: str) -> None:
        self.people = {k: v for k, v in self.people.items() if v[0] != user_id}

    async def linked_email(self, team_id: str, slack_user: str) -> str | None:
        return self.people.get((team_id, slack_user), (None, None))[1]

    async def linked_slack_user(self, team_id: str, email: str) -> str | None:
        return next((k[1] for k, v in self.people.items() if k[0] == team_id and v[1] == email.lower()), None)

    async def thread(self, channel: str, thread_ts: str, slack_user: str) -> Thread | None:
        return next((t for t in self.threads.values() if (t.channel, t.thread_ts, t.slack_user) == (channel, thread_ts, slack_user)), None)

    async def thread_by_id(self, thread_id: str) -> Thread | None:
        return self.threads.get(thread_id)

    async def add_thread(self, thread: Thread) -> Thread | None:
        if await self.thread(thread.channel, thread.thread_ts, thread.slack_user):
            return None
        self.threads[thread.id] = thread
        return thread

    async def set_chat(self, thread_id: str, kohda_thread_id: str | None) -> None:
        if thread_id in self.threads:
            self.threads[thread_id] = replace(self.threads[thread_id], kohda_thread_id=kohda_thread_id)

    async def card(self, task_id: str, slack_thread_id: str) -> Card | None:
        return self.cards_.get((task_id, slack_thread_id))

    async def cards(self, hours: float) -> list[Card]:
        return [c for c in self.cards_.values() if c.updated_at and c.updated_at > now() - timedelta(hours=hours)]

    async def save_card(self, card: Card, owner: str) -> None:
        key = (card.task_id, card.slack_thread_id)
        old = self.cards_.get(key)
        self.cards_[key] = replace(card, updated_at=old.updated_at if old and old.status == card.status else now())
        self.claims[key] = (owner, now())

    async def claim_card(self, card: Card, owner: str, stale: float, force: bool = False) -> bool:
        key = (card.task_id, card.slack_thread_id)
        held = self.claims.get(key)
        if key not in self.cards_ or (held and not force and held[0] != owner and held[1] > now() - timedelta(seconds=stale)):
            return False
        self.claims[key] = (owner, now())
        return True

    async def release_cards(self, owner: str) -> None:
        self.claims = {k: v for k, v in self.claims.items() if v[0] != owner}

    async def remove_card(self, card: Card) -> None:
        self.cards_.pop((card.task_id, card.slack_thread_id), None)
        self.claims.pop((card.task_id, card.slack_thread_id), None)
