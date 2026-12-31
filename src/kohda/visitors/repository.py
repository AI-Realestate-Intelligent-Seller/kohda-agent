"""Where visitor chats are kept: Postgres (cloud.visitor_*) or memory."""

from __future__ import annotations

import secrets
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.cloud.models import new_id, now

KEEP_DAYS = 30  # visitor chats


@dataclass
class Site:
    project_id: str
    public_id: str
    enabled: bool = False
    origins: list[str] = field(default_factory=list)
    waiting_origins: list[str] = field(default_factory=list)
    notes: str = ""
    contact_url: str = ""
    per_visitor: int = 15
    per_day: int = 300
    inquiry: dict | None = None
    pages: list[dict] = field(default_factory=list)
    pages_at: datetime | None = None
    pages_error: str = ""
    install_task_id: str | None = None


@dataclass
class Chat:
    id: str
    project_id: str
    visitor: str
    messages: list[dict] = field(default_factory=list)  # [{role: visitor|kohda|note, text}]
    draft: dict | None = None


@dataclass
class Message:
    id: str
    project_id: str
    name: str
    email: str
    message: str
    delivered: bool = False
    error: str = ""
    created_at: datetime | None = None


class VisitorRepo(Protocol):
    async def site(self, project_id: str) -> Site | None: ...
    async def by_public_id(self, public_id: str) -> Site | None: ...
    async def create(self, project_id: str) -> Site: ...
    async def save(self, site: Site) -> None: ...
    async def save_pages(self, project_id: str, pages: list[dict] | None, error: str) -> None: ...
    async def wait(self, project_id: str, origin: str) -> None: ...
    async def chat(self, project_id: str, chat_id: str, visitor: str) -> Chat | None: ...
    async def new_chat(self, project_id: str, visitor: str) -> Chat: ...
    async def save_chat(self, chat: Chat) -> None: ...
    async def take_draft(self, chat: Chat) -> bool: ...
    async def take(self, project_id: str, who: str, limit: int) -> bool: ...
    async def used(self, project_id: str, who: str) -> int: ...
    async def add_message(self, project_id: str, name: str, email: str, message: str) -> Message: ...
    async def save_message(self, m: Message) -> None: ...
    async def message(self, project_id: str, message_id: str) -> Message | None: ...
    async def messages(self, project_id: str) -> list[Message]: ...
    async def delete_message(self, project_id: str, message_id: str) -> None: ...


def _public_id() -> str:
    return "vis_" + secrets.token_urlsafe(12)


SITE = ("project_id, public_id, enabled, origins, waiting_origins, notes, contact_url, per_visitor, per_day, inquiry, pages,"
        " pages_at, pages_error, install_task_id")
MESSAGE = "id, project_id, name, email, message, delivered, error, created_at"


class PostgresVisitorRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def site(self, project_id: str) -> Site | None:
        rows = await self._all(f"select {SITE} from cloud.visitor_sites where project_id = %s", project_id)
        return Site(**rows[0]) if rows else None

    async def by_public_id(self, public_id: str) -> Site | None:
        rows = await self._all(f"select {SITE} from cloud.visitor_sites where public_id = %s", public_id)
        return Site(**rows[0]) if rows else None

    async def create(self, project_id: str) -> Site:
        await self._all("insert into cloud.visitor_sites (project_id, public_id) values (%s, %s) on conflict do nothing",
                        project_id, _public_id())
        found = await self.site(project_id)
        assert found
        return found

    async def save(self, site: Site) -> None:
        """The settings. What the website says is saved on its own (save_pages): it is read in the background."""
        await self._all("update cloud.visitor_sites set enabled = %s, origins = %s, waiting_origins = %s, notes = %s, contact_url = %s,"
                        " per_visitor = %s, per_day = %s, inquiry = %s, install_task_id = %s, updated_at = now() where project_id = %s",
                        site.enabled, site.origins, site.waiting_origins, site.notes, site.contact_url, site.per_visitor, site.per_day,
                        Jsonb(site.inquiry) if site.inquiry else None, site.install_task_id, site.project_id)

    async def save_pages(self, project_id: str, pages: list[dict] | None, error: str) -> None:
        await self._all("update cloud.visitor_sites set pages = coalesce(%s, pages), pages_at = now(), pages_error = %s where project_id = %s",
                        Jsonb(pages) if pages is not None else None, error, project_id)

    async def wait(self, project_id: str, origin: str) -> None:
        await self._all("update cloud.visitor_sites set waiting_origins = array_append(waiting_origins, %s) where project_id = %s"
                        " and not (%s = any(waiting_origins)) and not (%s = any(origins)) and cardinality(waiting_origins) < 5",
                        origin, project_id, origin, origin)

    async def chat(self, project_id: str, chat_id: str, visitor: str) -> Chat | None:
        rows = await self._all("select id, project_id, visitor, messages, draft from cloud.visitor_chats where id = %s and project_id = %s"
                               " and visitor = %s", chat_id, project_id, visitor)
        return Chat(**rows[0]) if rows else None

    async def new_chat(self, project_id: str, visitor: str) -> Chat:
        await self._all("delete from cloud.visitor_chats where project_id = %s and updated_at < now() - %s * interval '1 day'",
                        project_id, KEEP_DAYS)
        await self._all("delete from cloud.visitor_counts where project_id = %s and day < current_date - %s::int", project_id, KEEP_DAYS)
        chat = Chat(id="vch_" + secrets.token_urlsafe(24), project_id=project_id, visitor=visitor)
        await self._all("insert into cloud.visitor_chats (id, project_id, visitor) values (%s, %s, %s)", chat.id, project_id, visitor)
        return chat

    async def save_chat(self, chat: Chat) -> None:
        await self._all("update cloud.visitor_chats set messages = %s, draft = %s, updated_at = now() where id = %s",
                        Jsonb(chat.messages), Jsonb(chat.draft) if chat.draft else None, chat.id)

    async def take_draft(self, chat: Chat) -> bool:
        return bool(await self._all("update cloud.visitor_chats set draft = null, updated_at = now() where id = %s and draft is not null"
                                    " returning id", chat.id))

    async def take(self, project_id: str, who: str, limit: int) -> bool:
        if limit < 1:
            return False
        return bool(await self._all("insert into cloud.visitor_counts as c (project_id, who, n) values (%s, %s, 1)"
                                    " on conflict (project_id, day, who) do update set n = c.n + 1 where c.n < %s returning n",
                                    project_id, who, limit))

    async def used(self, project_id: str, who: str) -> int:
        rows = await self._all("select n from cloud.visitor_counts where project_id = %s and day = current_date and who = %s", project_id, who)
        return rows[0]["n"] if rows else 0

    async def add_message(self, project_id: str, name: str, email: str, message: str) -> Message:
        rows = await self._all(f"insert into cloud.visitor_messages (id, project_id, name, email, message) values (%s, %s, %s, %s, %s)"
                               f" returning {MESSAGE}", new_id("vms"), project_id, name, email, message)
        return Message(**rows[0])

    async def save_message(self, m: Message) -> None:
        await self._all("update cloud.visitor_messages set delivered = %s, error = %s where id = %s", m.delivered, m.error, m.id)

    async def message(self, project_id: str, message_id: str) -> Message | None:
        rows = await self._all(f"select {MESSAGE} from cloud.visitor_messages where project_id = %s and id = %s", project_id, message_id)
        return Message(**rows[0]) if rows else None

    async def messages(self, project_id: str) -> list[Message]:
        return [Message(**r) for r in await self._all(f"select {MESSAGE} from cloud.visitor_messages where project_id = %s"
                                                      " order by created_at desc limit 50", project_id)]

    async def delete_message(self, project_id: str, message_id: str) -> None:
        await self._all("delete from cloud.visitor_messages where project_id = %s and id = %s", project_id, message_id)


class MemoryVisitorRepo:
    """Tests and local runs without a database."""

    def __init__(self) -> None:
        self.sites: dict[str, Site] = {}
        self.chats: dict[str, Chat] = {}
        self.counts: dict[tuple[str, str, str], int] = {}
        self.sent: dict[str, Message] = {}

    async def site(self, project_id: str) -> Site | None:
        return deepcopy(self.sites.get(project_id))

    async def by_public_id(self, public_id: str) -> Site | None:
        return deepcopy(next((s for s in self.sites.values() if s.public_id == public_id), None))

    async def create(self, project_id: str) -> Site:
        return deepcopy(self.sites.setdefault(project_id, Site(project_id=project_id, public_id=_public_id())))

    async def save(self, site: Site) -> None:
        old = self.sites[site.project_id]
        self.sites[site.project_id] = replace(deepcopy(site), pages=old.pages, pages_at=old.pages_at, pages_error=old.pages_error)

    async def save_pages(self, project_id: str, pages: list[dict] | None, error: str) -> None:
        s = self.sites[project_id]
        s.pages, s.pages_at, s.pages_error = s.pages if pages is None else pages, now(), error

    async def wait(self, project_id: str, origin: str) -> None:
        s = self.sites[project_id]
        if origin not in (*s.waiting_origins, *s.origins) and len(s.waiting_origins) < 5:
            s.waiting_origins.append(origin)

    async def chat(self, project_id: str, chat_id: str, visitor: str) -> Chat | None:
        c = self.chats.get(chat_id)
        return deepcopy(c) if c and (c.project_id, c.visitor) == (project_id, visitor) else None

    async def new_chat(self, project_id: str, visitor: str) -> Chat:
        chat = Chat(id="vch_" + secrets.token_urlsafe(24), project_id=project_id, visitor=visitor)
        self.chats[chat.id] = chat
        return deepcopy(chat)

    async def save_chat(self, chat: Chat) -> None:
        self.chats[chat.id] = deepcopy(chat)

    async def take_draft(self, chat: Chat) -> bool:
        kept = self.chats[chat.id]
        had, kept.draft = kept.draft, None
        return bool(had)

    async def take(self, project_id: str, who: str, limit: int) -> bool:
        key = (project_id, date.today().isoformat(), who)
        if self.counts.get(key, 0) >= limit:
            return False
        self.counts[key] = self.counts.get(key, 0) + 1
        return True

    async def used(self, project_id: str, who: str) -> int:
        return self.counts.get((project_id, date.today().isoformat(), who), 0)

    async def add_message(self, project_id: str, name: str, email: str, message: str) -> Message:
        m = Message(id=new_id("vms"), project_id=project_id, name=name, email=email, message=message, created_at=now())
        self.sent[m.id] = m
        return replace(m)

    async def save_message(self, m: Message) -> None:
        self.sent[m.id] = replace(m)

    async def message(self, project_id: str, message_id: str) -> Message | None:
        m = self.sent.get(message_id)
        return replace(m) if m and m.project_id == project_id else None

    async def messages(self, project_id: str) -> list[Message]:
        return [replace(m) for m in reversed(self.sent.values()) if m.project_id == project_id][:50]

    async def delete_message(self, project_id: str, message_id: str) -> None:
        if await self.message(project_id, message_id):
            del self.sent[message_id]
