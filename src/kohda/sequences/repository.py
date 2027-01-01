"""Where follow-up emails are kept: Postgres (cloud.email_sequences, email_unsubscribes) or memory. When to send and when to
stop is decided in service.py."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from kohda.cloud.models import now


@dataclass
class Sequence:
    id: str
    workspace_id: str
    user_id: str
    action_id: str
    sender_name: str
    account: str
    to_email: str
    subject: str
    emails: list[dict]
    token: str
    due_at: datetime
    sent: list[dict] = field(default_factory=list)
    status: str = "active"
    note: str = ""
    hold_until: datetime | None = None
    sending_at: datetime | None = None
    created_at: datetime = field(default_factory=now)


class SequenceRepo(Protocol):
    async def add(self, s: Sequence) -> bool: ...  # False: this person already gets one from this sender
    async def by_action(self, action_id: str) -> Sequence | None: ...
    async def by_token(self, token: str) -> Sequence | None: ...
    async def mine(self, workspace_id: str, user_id: str) -> list[Sequence]: ...
    async def claim(self, lease: timedelta) -> Sequence | None: ...  # one that is due, held for this server
    async def begin(self, sequence_id: str) -> bool: ...  # False: it ended since, or they unsubscribed
    async def record(self, s: Sequence, sent: dict, due_at: datetime | None) -> None: ...  # None: that was the last one
    async def hold(self, sequence_id: str, until: datetime, note: str) -> None: ...
    async def end(self, sequence_id: str, status: str, note: str = "") -> bool: ...
    async def unsubscribed(self, workspace_id: str, email: str) -> bool: ...
    async def unsubscribe(self, workspace_id: str, email: str) -> None: ...  # and every sequence to them stops
    async def member_left(self, workspace_id: str, user_id: str) -> None: ...


class PostgresSequenceRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def _one(self, sql: str, *args: Any) -> Sequence | None:
        rows = await self._all(sql, *args)
        return Sequence(**rows[0]) if rows else None

    async def add(self, s: Sequence) -> bool:
        return bool(await self._all(
            "insert into cloud.email_sequences (id, workspace_id, user_id, action_id, sender_name, account, to_email, subject, emails, token, due_at)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s) on conflict do nothing returning id",
            s.id, s.workspace_id, s.user_id, s.action_id, s.sender_name, s.account, s.to_email, s.subject, json.dumps(s.emails), s.token, s.due_at))

    async def by_action(self, action_id: str) -> Sequence | None:
        return await self._one("select * from cloud.email_sequences where action_id = %s", action_id)

    async def by_token(self, token: str) -> Sequence | None:
        return await self._one("select * from cloud.email_sequences where token = %s", token)

    async def mine(self, workspace_id: str, user_id: str) -> list[Sequence]:
        return [Sequence(**r) for r in await self._all(
            "select * from cloud.email_sequences where workspace_id = %s and user_id = %s"
            " order by (status = 'active') desc, created_at desc limit 50", workspace_id, user_id)]

    async def claim(self, lease: timedelta) -> Sequence | None:
        return await self._one(
            "update cloud.email_sequences set hold_until = now() + %s where id = (select id from cloud.email_sequences"
            " where status = 'active' and due_at <= now() and (hold_until is null or hold_until <= now())"
            " order by due_at limit 1 for update skip locked) returning *", lease)

    async def begin(self, sequence_id: str) -> bool:
        return bool(await self._all(
            "update cloud.email_sequences s set sending_at = now() where id = %s and status = 'active' and not exists"
            " (select 1 from cloud.email_unsubscribes u where u.workspace_id = s.workspace_id and u.email = s.to_email) returning id", sequence_id))

    async def record(self, s: Sequence, sent: dict, due_at: datetime | None) -> None:
        await self._all("update cloud.email_sequences set sent = sent || %s::jsonb, due_at = coalesce(%s::timestamptz, due_at), hold_until = null,"
                        " sending_at = null, note = case when status = 'active' then '' else note end,"
                        " status = case when status = 'active' and %s then 'done' else status end where id = %s",
                        json.dumps([sent]), due_at, due_at is None, s.id)

    async def hold(self, sequence_id: str, until: datetime, note: str) -> None:
        await self._all("update cloud.email_sequences set hold_until = %s, note = %s where id = %s and status = 'active'", until, note, sequence_id)

    async def end(self, sequence_id: str, status: str, note: str = "") -> bool:
        return bool(await self._all("update cloud.email_sequences set status = %s, note = %s where id = %s and status = 'active' returning id",
                                    status, note, sequence_id))

    async def unsubscribed(self, workspace_id: str, email: str) -> bool:
        return bool(await self._all("select 1 as x from cloud.email_unsubscribes where workspace_id = %s and email = %s", workspace_id, email))

    async def unsubscribe(self, workspace_id: str, email: str) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("insert into cloud.email_unsubscribes (workspace_id, email) values (%s, %s) on conflict do nothing", (workspace_id, email))
            await conn.execute("update cloud.email_sequences set status = 'unsubscribed', note = '' where workspace_id = %s and to_email = %s"
                               " and status = 'active'", (workspace_id, email))

    async def member_left(self, workspace_id: str, user_id: str) -> None:
        await self._all("update cloud.email_sequences set status = 'stopped', note = 'The sender left the workspace.'"
                        " where workspace_id = %s and user_id = %s and status = 'active'", workspace_id, user_id)


class MemorySequenceRepo:
    """Tests and quick local runs."""

    def __init__(self) -> None:
        self.rows: dict[str, Sequence] = {}
        self.gone: set[tuple[str, str]] = set()

    def _find(self, **want: Any) -> list[Sequence]:
        return [s for s in self.rows.values() if all(getattr(s, k) == v for k, v in want.items())]

    async def add(self, s: Sequence) -> bool:
        if self._find(action_id=s.action_id) or self._find(workspace_id=s.workspace_id, user_id=s.user_id, to_email=s.to_email, status="active"):
            return False
        self.rows[s.id] = replace(s)
        return True

    async def by_action(self, action_id: str) -> Sequence | None:
        return next(iter(self._find(action_id=action_id)), None)

    async def by_token(self, token: str) -> Sequence | None:
        return next(iter(self._find(token=token)), None)

    async def mine(self, workspace_id: str, user_id: str) -> list[Sequence]:
        found = sorted(self._find(workspace_id=workspace_id, user_id=user_id), key=lambda s: s.created_at, reverse=True)
        return sorted(found, key=lambda s: s.status != "active")[:50]

    async def claim(self, lease: timedelta) -> Sequence | None:
        due = [s for s in self._find(status="active") if s.due_at <= now() and (s.hold_until is None or s.hold_until <= now())]
        if not due:
            return None
        s = min(due, key=lambda s: s.due_at)
        s.hold_until = now() + lease
        return replace(s, sent=list(s.sent))

    async def begin(self, sequence_id: str) -> bool:
        s = self.rows[sequence_id]
        if s.status != "active" or (s.workspace_id, s.to_email) in self.gone:
            return False
        s.sending_at = now()
        return True

    async def record(self, s: Sequence, sent: dict, due_at: datetime | None) -> None:
        row = self.rows[s.id]
        row.sent, row.due_at, row.hold_until, row.sending_at = [*row.sent, sent], due_at or row.due_at, None, None
        if row.status == "active":
            row.note, row.status = "", "active" if due_at else "done"

    async def hold(self, sequence_id: str, until: datetime, note: str) -> None:
        if (s := self.rows[sequence_id]).status == "active":
            s.hold_until, s.note = until, note

    async def end(self, sequence_id: str, status: str, note: str = "") -> bool:
        s = self.rows[sequence_id]
        if s.status != "active":
            return False
        s.status, s.note = status, note
        return True

    async def unsubscribed(self, workspace_id: str, email: str) -> bool:
        return (workspace_id, email) in self.gone

    async def unsubscribe(self, workspace_id: str, email: str) -> None:
        self.gone.add((workspace_id, email))
        for s in self._find(workspace_id=workspace_id, to_email=email, status="active"):
            s.status, s.note = "unsubscribed", ""

    async def member_left(self, workspace_id: str, user_id: str) -> None:
        for s in self._find(workspace_id=workspace_id, user_id=user_id, status="active"):
            s.status, s.note = "stopped", "The sender left the workspace."
