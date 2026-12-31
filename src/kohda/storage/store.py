"""Kohda's own records: conversations, the action log and usage. The chat messages themselves live in LangGraph's
checkpoints. Everything is in the `kohda` Postgres schema, apart from the Hub's tables."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.core.caller import Caller
from kohda.core.trace import traced_methods

SCHEMA_SQL = """
create schema if not exists kohda;
create table if not exists kohda.threads (
  id text primary key,
  user_id text not null,
  user_name text not null,
  user_email text not null,
  title text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists threads_user_idx on kohda.threads (user_id, updated_at desc);
create table if not exists kohda.actions (
  id text primary key,
  thread_id text,
  tool_call_id text not null unique,
  user_id text not null,
  user_name text not null,
  user_email text not null,
  skill text not null,
  method text not null,
  path text not null,
  body jsonb,
  summary text not null,
  status text not null default 'pending',
  result text,
  created_at timestamptz not null default now(),
  decided_at timestamptz
);
create index if not exists actions_thread_idx on kohda.actions (thread_id, status);
create index if not exists actions_created_idx on kohda.actions (created_at desc);
create table if not exists kohda.usage (
  id bigint generated always as identity primary key,
  thread_id text,
  user_id text not null,
  user_name text not null,
  user_email text not null,
  model text,
  asked int not null default 0,
  input_tokens bigint not null default 0,
  output_tokens bigint not null default 0,
  cache_read bigint not null default 0,
  cache_write bigint not null default 0,
  created_at timestamptz not null default now()
);
create index if not exists usage_user_idx on kohda.usage (user_id, created_at);
create index if not exists usage_created_idx on kohda.usage (created_at);
create table if not exists kohda.memories (
  id text primary key,
  user_id text not null,
  note text not null,
  created_at timestamptz not null default now()
);
create index if not exists memories_user_idx on kohda.memories (user_id, created_at);
alter table kohda.usage add column if not exists searches int not null default 0;
create table if not exists kohda.settings (
  id int primary key default 1 check (id = 1),
  data jsonb not null,
  updated_by text not null,
  updated_at timestamptz not null default now()
);
alter table kohda.threads add column if not exists bookmarked_at timestamptz;
alter table kohda.threads add column if not exists archived_at timestamptz;
alter table kohda.threads add column if not exists marks jsonb not null default '[]';
create table if not exists kohda.shares (
  id text primary key,
  thread_id text not null unique references kohda.threads (id) on delete cascade,
  user_id text not null,
  project_id text not null default '',
  who text not null,
  title text not null,
  messages jsonb not null,
  created_at timestamptz not null default now()
);
"""

MAX_NOTES = 60
RECENT = 30  # chats in the list; bookmarked ones are always there
CHANGES = ("title", "bookmarked_at", "archived_at", "marks")  # what update_thread may set
ACTIONS_OF = "(%s::text[] is null or (user_id = any(%s::text[]) and method <> 'GET'))"
RAG_USAGE = ("embedding_tokens", "rerank_tokens", "retrievals")


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Proposal:
    tool_call_id: str
    skill: str
    method: str
    path: str
    body: Any
    summary: str


class Store(Protocol):
    async def create_thread(self, caller: Caller, title: str) -> str: ...
    async def get_thread(self, user_id: str, thread_id: str) -> dict | None: ...
    async def list_threads(self, user_id: str, archived: bool = False) -> list[dict]: ...
    async def marked_threads(self, user_id: str) -> list[dict]: ...  # the ones with a bookmarked answer
    async def update_thread(self, thread_id: str, **changes: Any) -> None: ...
    async def share_of(self, thread_id: str) -> dict | None: ...
    async def share(self, share_id: str) -> dict | None: ...
    async def save_share(self, share: dict) -> None: ...
    async def delete_share(self, thread_id: str) -> None: ...
    async def touch(self, thread_id: str) -> None: ...
    async def delete_thread(self, thread_id: str) -> None: ...
    async def questions_today(self, user_id: str) -> int: ...
    async def chats_today(self, user_id: str) -> int: ...
    async def searches_today(self, user_id: str) -> int: ...
    async def saved_rules(self) -> dict | None: ...
    async def save_rules(self, data: dict, by: str) -> None: ...
    async def add_usage(self, thread_id: str, caller: Caller, model: str | None, asked: int, tokens: dict[str, int]) -> None: ...
    async def add_proposals(self, thread_id: str, caller: Caller, proposals: list[Proposal]) -> None: ...
    async def thread_actions(self, thread_id: str) -> list[dict]: ...
    async def move(self, thread_id: str, from_status: str, to_status: str, result: str | None = None) -> list[dict]: ...
    async def finish(self, action_id: str, status: str, result: str) -> None: ...
    # users: only these people (an app's own admin page), and only changes: an app's reads are logged as actions too
    async def action_log(self, limit: int = 300, users: list[str] | None = None) -> list[dict]: ...
    async def usage(self, days: int, users: list[str] | None = None) -> list[dict]: ...
    async def actions_run(self, days: int, users: list[str] | None = None) -> int: ...
    async def notes(self, user_id: str) -> list[dict]: ...
    async def add_note(self, user_id: str, note: str) -> str | None: ...
    async def forget_note(self, user_id: str, note_id: str) -> bool: ...


# ---------------------------------------------------------------- Postgres


@traced_methods
class PostgresStore:
    def __init__(self, pool: Any):
        self.pool = pool

    async def setup(self) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(SCHEMA_SQL)

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def _one(self, sql: str, *args: Any) -> dict | None:
        rows = await self._all(sql, *args)
        return rows[0] if rows else None

    async def create_thread(self, caller: Caller, title: str) -> str:
        thread_id = str(uuid.uuid4())
        await self._all(
            "insert into kohda.threads (id, user_id, user_name, user_email, title) values (%s, %s, %s, %s, %s)",
            thread_id, caller.id, caller.name, caller.email, title,
        )
        return thread_id

    async def get_thread(self, user_id: str, thread_id: str) -> dict | None:
        return await self._one("select * from kohda.threads where id = %s and user_id = %s", thread_id, user_id)

    async def list_threads(self, user_id: str, archived: bool = False) -> list[dict]:
        what = "select id, title, updated_at, bookmarked_at, archived_at from kohda.threads where user_id = %s"
        if archived:
            return await self._all(f"{what} and archived_at is not null order by updated_at desc limit 200", user_id)
        return await self._all(
            f"""select * from (({what} and archived_at is null and bookmarked_at is null order by updated_at desc limit {RECENT})
                union all ({what} and archived_at is null and bookmarked_at is not null)) t order by updated_at desc""", user_id, user_id)

    async def marked_threads(self, user_id: str) -> list[dict]:
        return await self._all("select id, title, marks from kohda.threads where user_id = %s and marks <> '[]'::jsonb", user_id)

    async def update_thread(self, thread_id: str, **changes: Any) -> None:
        assert changes and set(changes) <= set(CHANGES)
        values = [Jsonb(v) if k == "marks" else v for k, v in changes.items()]
        await self._all(f"update kohda.threads set {', '.join(f'{k} = %s' for k in changes)} where id = %s", *values, thread_id)

    async def share_of(self, thread_id: str) -> dict | None:
        return await self._one("select * from kohda.shares where thread_id = %s", thread_id)

    async def share(self, share_id: str) -> dict | None:
        return await self._one("select * from kohda.shares where id = %s", share_id)

    async def save_share(self, share: dict) -> None:
        await self._all(
            """insert into kohda.shares (id, thread_id, user_id, project_id, who, title, messages) values (%s, %s, %s, %s, %s, %s, %s)
               on conflict (thread_id) do update set who = excluded.who, title = excluded.title, messages = excluded.messages, created_at = now()""",
            share["id"], share["thread_id"], share["user_id"], share["project_id"], share["who"], share["title"], Jsonb(share["messages"]))

    async def delete_share(self, thread_id: str) -> None:
        await self._all("delete from kohda.shares where thread_id = %s", thread_id)

    async def touch(self, thread_id: str) -> None:
        await self._all("update kohda.threads set updated_at = now() where id = %s", thread_id)

    async def delete_thread(self, thread_id: str) -> None:
        # The action log keeps its rows (thread_id stays, pointing at a deleted chat).
        await self._all("delete from kohda.threads where id = %s", thread_id)

    async def notes(self, user_id: str) -> list[dict]:
        return await self._all("select id, note, created_at from kohda.memories where user_id = %s order by created_at limit %s", user_id, MAX_NOTES)

    async def add_note(self, user_id: str, note: str) -> str | None:
        """None when they already have MAX_NOTES (one has to be forgotten first)."""
        note_id = "n" + uuid.uuid4().hex[:7]
        row = await self._one(
            "insert into kohda.memories (id, user_id, note) select %s, %s, %s "
            "where (select count(*) from kohda.memories where user_id = %s) < %s returning id",
            note_id, user_id, note, user_id, MAX_NOTES,
        )
        return row["id"] if row else None

    async def forget_note(self, user_id: str, note_id: str) -> bool:
        return bool(await self._all("delete from kohda.memories where id = %s and user_id = %s returning id", note_id, user_id))

    async def questions_today(self, user_id: str) -> int:
        row = await self._one(
            "select coalesce(sum(asked), 0)::int as n from kohda.usage where user_id = %s and created_at > now() - interval '24 hours'",
            user_id,
        )
        return int(row["n"]) if row else 0

    async def chats_today(self, user_id: str) -> int:
        # From usage, not threads: deleting a chat doesn't give one back.
        row = await self._one(
            """select count(*)::int as n from (select 1 from kohda.usage where user_id = %s and asked > 0
               group by thread_id having min(created_at) > now() - interval '24 hours') started""",
            user_id,
        )
        return int(row["n"]) if row else 0

    async def searches_today(self, user_id: str) -> int:
        row = await self._one(
            "select coalesce(sum(searches), 0)::int as n from kohda.usage where user_id = %s and created_at > now() - interval '24 hours'",
            user_id,
        )
        return int(row["n"]) if row else 0

    async def saved_rules(self) -> dict | None:
        return await self._one("select data, updated_by, updated_at from kohda.settings where id = 1")

    async def save_rules(self, data: dict, by: str) -> None:
        await self._all(
            """insert into kohda.settings (id, data, updated_by) values (1, %s, %s)
               on conflict (id) do update set data = excluded.data, updated_by = excluded.updated_by, updated_at = now()""",
            Jsonb(data), by,
        )

    async def add_usage(self, thread_id: str, caller: Caller, model: str | None, asked: int, tokens: dict[str, int]) -> None:
        # The RAG counters exist only once its migration ran (rag/migrations/0001): written only when there is something.
        rag = [k for k in RAG_USAGE if tokens.get(k)]
        await self._all(
            f"""insert into kohda.usage (thread_id, user_id, user_name, user_email, model, asked, input_tokens, output_tokens, cache_read, cache_write, searches{''.join(', ' + k for k in rag)})
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s{', %s' * len(rag)})""",
            thread_id, caller.id, caller.name, caller.email, model, asked,
            tokens.get("input", 0), tokens.get("output", 0), tokens.get("cache_read", 0), tokens.get("cache_write", 0),
            tokens.get("searches", 0), *[tokens[k] for k in rag],
        )

    async def add_proposals(self, thread_id: str, caller: Caller, proposals: list[Proposal]) -> None:
        async with self.pool.connection() as conn:
            for p in proposals:
                await conn.execute(
                    """insert into kohda.actions (id, thread_id, tool_call_id, user_id, user_name, user_email, skill, method, path, body, summary)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict (tool_call_id) do nothing""",
                    (str(uuid.uuid4()), thread_id, p.tool_call_id, caller.id, caller.name, caller.email,
                     p.skill, p.method, p.path, Jsonb(p.body), p.summary),
                )

    async def thread_actions(self, thread_id: str) -> list[dict]:
        return await self._all("select * from kohda.actions where thread_id = %s order by created_at", thread_id)

    async def move(self, thread_id: str, from_status: str, to_status: str, result: str | None = None) -> list[dict]:
        # One statement: two Confirm taps can't both claim the same actions.
        return await self._all(
            """update kohda.actions set status = %s, result = coalesce(%s, result), decided_at = now()
               where thread_id = %s and status = %s returning *""",
            to_status, result, thread_id, from_status,
        )

    async def finish(self, action_id: str, status: str, result: str) -> None:
        await self._all("update kohda.actions set status = %s, result = %s, decided_at = now() where id = %s", status, result, action_id)

    async def action_log(self, limit: int = 300, users: list[str] | None = None) -> list[dict]:
        return await self._all(f"select * from kohda.actions where {ACTIONS_OF} order by created_at desc limit %s", users, users, limit)

    async def usage(self, days: int, users: list[str] | None = None) -> list[dict]:
        cols = await self._all("select column_name from information_schema.columns where table_schema = 'kohda' and table_name = 'usage'")
        have = {c["column_name"] for c in cols}
        rag = "".join(f", sum({k})::bigint as {k}" for k in RAG_USAGE if k in have)
        return await self._all(
            f"""select user_name as name, user_email as email, sum(asked)::int as questions,
                      sum(input_tokens)::bigint as input, sum(output_tokens)::bigint as output,
                      sum(cache_read)::bigint as cache_read, sum(cache_write)::bigint as cache_write,
                      sum(searches)::int as searches{rag}
               from kohda.usage where created_at > now() - make_interval(days => %s)
                 and (%s::text[] is null or user_id = any(%s::text[]))
               group by user_name, user_email""",
            days, users, users,
        )

    async def actions_run(self, days: int, users: list[str] | None = None) -> int:
        row = await self._one(
            "select count(*)::int as n from kohda.actions where status in ('done', 'failed') and created_at > now() - make_interval(days => %s)"
            f" and {ACTIONS_OF}",
            days, users, users,
        )
        return int(row["n"]) if row else 0


# ---------------------------------------------------------------- In memory (tests, quick local runs)


@dataclass
@traced_methods
class MemoryStore:
    threads: dict[str, dict] = field(default_factory=dict)
    actions: list[dict] = field(default_factory=list)
    usage_rows: list[dict] = field(default_factory=list)
    memories: list[dict] = field(default_factory=list)
    rules: dict | None = None
    shares: dict[str, dict] = field(default_factory=dict)  # by chat

    async def setup(self) -> None:
        return None

    async def notes(self, user_id: str) -> list[dict]:
        return [m for m in self.memories if m["user_id"] == user_id][:MAX_NOTES]

    async def add_note(self, user_id: str, note: str) -> str | None:
        if len(await self.notes(user_id)) >= MAX_NOTES:
            return None
        note_id = "n" + uuid.uuid4().hex[:7]
        self.memories.append({"id": note_id, "user_id": user_id, "note": note, "created_at": now()})
        return note_id

    async def forget_note(self, user_id: str, note_id: str) -> bool:
        before = len(self.memories)
        self.memories = [m for m in self.memories if not (m["id"] == note_id and m["user_id"] == user_id)]
        return len(self.memories) < before

    async def create_thread(self, caller: Caller, title: str) -> str:
        thread_id = str(uuid.uuid4())
        t = now()
        self.threads[thread_id] = {"id": thread_id, "user_id": caller.id, "user_name": caller.name, "user_email": caller.email,
                                   "title": title, "created_at": t, "updated_at": t,
                                   "bookmarked_at": None, "archived_at": None, "marks": []}
        return thread_id

    async def get_thread(self, user_id: str, thread_id: str) -> dict | None:
        t = self.threads.get(thread_id)
        return t if t and t["user_id"] == user_id else None

    async def list_threads(self, user_id: str, archived: bool = False) -> list[dict]:
        mine = [t for t in self.threads.values() if t["user_id"] == user_id and bool(t["archived_at"]) == archived]
        mine.sort(key=lambda t: t["updated_at"], reverse=True)
        if archived:
            return mine[:200]
        recent = {t["id"] for t in [t for t in mine if not t["bookmarked_at"]][:RECENT]}
        return [t for t in mine if t["bookmarked_at"] or t["id"] in recent]

    async def marked_threads(self, user_id: str) -> list[dict]:
        return [t for t in self.threads.values() if t["user_id"] == user_id and t["marks"]]

    async def update_thread(self, thread_id: str, **changes: Any) -> None:
        assert changes and set(changes) <= set(CHANGES)
        if thread_id in self.threads:
            self.threads[thread_id].update(changes)

    async def share_of(self, thread_id: str) -> dict | None:
        return self.shares.get(thread_id)

    async def share(self, share_id: str) -> dict | None:
        return next((s for s in self.shares.values() if s["id"] == share_id), None)

    async def save_share(self, share: dict) -> None:
        known = self.shares.get(share["thread_id"])
        self.shares[share["thread_id"]] = {**share, "id": known["id"] if known else share["id"], "created_at": now()}

    async def delete_share(self, thread_id: str) -> None:
        self.shares.pop(thread_id, None)

    async def touch(self, thread_id: str) -> None:
        if thread_id in self.threads:
            self.threads[thread_id]["updated_at"] = now()

    async def delete_thread(self, thread_id: str) -> None:
        self.threads.pop(thread_id, None)
        self.shares.pop(thread_id, None)

    async def questions_today(self, user_id: str) -> int:
        since = now() - timedelta(hours=24)
        return sum(u["asked"] for u in self.usage_rows if u["user_id"] == user_id and u["created_at"] > since)

    async def chats_today(self, user_id: str) -> int:
        first: dict[str, datetime] = {}
        for u in self.usage_rows:
            if u["user_id"] == user_id and u["asked"]:
                first.setdefault(u["thread_id"], u["created_at"])
        return sum(1 for at in first.values() if at > now() - timedelta(hours=24))

    async def searches_today(self, user_id: str) -> int:
        since = now() - timedelta(hours=24)
        return sum(u.get("searches", 0) for u in self.usage_rows if u["user_id"] == user_id and u["created_at"] > since)

    async def saved_rules(self) -> dict | None:
        return self.rules

    async def save_rules(self, data: dict, by: str) -> None:
        self.rules = {"data": data, "updated_by": by, "updated_at": now()}

    async def add_usage(self, thread_id: str, caller: Caller, model: str | None, asked: int, tokens: dict[str, int]) -> None:
        self.usage_rows.append({"thread_id": thread_id, "user_id": caller.id, "name": caller.name, "email": caller.email,
                                "model": model, "asked": asked, "created_at": now(), **tokens})

    async def add_proposals(self, thread_id: str, caller: Caller, proposals: list[Proposal]) -> None:
        known = {a["tool_call_id"] for a in self.actions}
        for p in proposals:
            if p.tool_call_id in known:
                continue
            self.actions.append({"id": str(uuid.uuid4()), "thread_id": thread_id, "tool_call_id": p.tool_call_id,
                                 "user_id": caller.id, "user_name": caller.name, "user_email": caller.email,
                                 "skill": p.skill, "method": p.method, "path": p.path, "body": p.body, "summary": p.summary,
                                 "status": "pending", "result": None, "created_at": now(), "decided_at": None})

    async def thread_actions(self, thread_id: str) -> list[dict]:
        return [a for a in self.actions if a["thread_id"] == thread_id]

    async def move(self, thread_id: str, from_status: str, to_status: str, result: str | None = None) -> list[dict]:
        moved = []
        for a in self.actions:
            if a["thread_id"] == thread_id and a["status"] == from_status:
                a.update(status=to_status, decided_at=now(), result=result if result is not None else a["result"])
                moved.append(dict(a))
        return moved

    async def finish(self, action_id: str, status: str, result: str) -> None:
        for a in self.actions:
            if a["id"] == action_id:
                a.update(status=status, result=result, decided_at=now())

    def _actions_of(self, users: list[str] | None) -> list[dict]:
        return [a for a in self.actions if users is None or (a["user_id"] in users and a["method"] != "GET")]

    async def action_log(self, limit: int = 300, users: list[str] | None = None) -> list[dict]:
        return sorted(self._actions_of(users), key=lambda a: a["created_at"], reverse=True)[:limit]

    async def usage(self, days: int, users: list[str] | None = None) -> list[dict]:
        since = now() - timedelta(days=days)
        people: dict[str, dict] = {}
        for u in self.usage_rows:
            if u["created_at"] <= since or (users is not None and u["user_id"] not in users):
                continue
            p = people.setdefault(u["email"], {"name": u["name"], "email": u["email"], "questions": 0, "input": 0,
                                               "output": 0, "cache_read": 0, "cache_write": 0, "searches": 0})
            p["questions"] += u["asked"]
            for k in ("input", "output", "cache_read", "cache_write", "searches", *RAG_USAGE):
                p[k] = p.get(k, 0) + u.get(k, 0)
        return list(people.values())

    async def actions_run(self, days: int, users: list[str] | None = None) -> int:
        since = now() - timedelta(days=days)
        return sum(1 for a in self._actions_of(users) if a["status"] in ("done", "failed") and a["created_at"] > since)
