"""The preview of a coding task's work, served by Kohda itself: no host, no sign-in, nothing else within reach.

The pages were drawn on the AI's machine (on_machine/preview.py): their HTML, styles and pictures, without scripts. They
come from a repository, so they are never trusted: the web app shows them in a frame where no script can run, and their
files are served so that a browser won't run them either (cloud/routes/previews.py). A link lives an hour; the preview
is deleted when its task is decided or changed.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.cloud.models import now
from kohda.core.config import settings
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.coding.previews")
LIVES = timedelta(hours=1)
FRESH = timedelta(minutes=30)  # a link with less left than this is replaced when someone asks for one
KEEP_DAYS = 14  # a preview nobody decided on
MAX_PAGES, MAX_BYTES = 40, 40_000_000
_TYPE = re.compile(r"text/css|(?:image|font)/[a-z0-9.+-]{2,40}")
_NAME = re.compile(r"[0-9a-f]{16}\.[a-z0-9]{2,5}")


@dataclass
class Preview:
    task_id: str
    pages: list[dict]  # [{path, title, text, chat}]
    token: str | None = None
    expires_at: datetime | None = None


File = tuple[str, bytes]  # (type, content)


class PreviewRepo(Protocol):
    async def save(self, task_id: str, pages: list[dict], files: dict[str, File]) -> None: ...
    async def get(self, task_id: str) -> Preview | None: ...
    async def by_token(self, token: str) -> Preview | None: ...
    async def set_link(self, task_id: str, token: str, expires_at: datetime) -> None: ...
    async def file(self, task_id: str, name: str) -> File | None: ...
    async def delete(self, task_id: str) -> None: ...


class PostgresPreviewRepo:
    COLUMNS = "task_id, pages, token, expires_at"

    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def save(self, task_id: str, pages: list[dict], files: dict[str, File]) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("delete from cloud.coding_previews where task_id = %s or created_at < now() - %s * interval '1 day'",
                               (task_id, KEEP_DAYS))
            await conn.execute("insert into cloud.coding_previews (task_id, pages) values (%s, %s)", (task_id, Jsonb(pages)))
            async with conn.cursor() as cur:
                await cur.executemany("insert into cloud.coding_preview_files (task_id, name, type, content) values (%s, %s, %s, %s)",
                                      [(task_id, name, kind, body) for name, (kind, body) in files.items()])

    async def get(self, task_id: str) -> Preview | None:
        rows = await self._all(f"select {self.COLUMNS} from cloud.coding_previews where task_id = %s", task_id)
        return Preview(**rows[0]) if rows else None

    async def by_token(self, token: str) -> Preview | None:
        rows = await self._all(f"select {self.COLUMNS} from cloud.coding_previews where token = %s and expires_at > now()", token)
        return Preview(**rows[0]) if rows else None

    async def set_link(self, task_id: str, token: str, expires_at: datetime) -> None:
        await self._all("update cloud.coding_previews set token = %s, expires_at = %s where task_id = %s", token, expires_at, task_id)

    async def file(self, task_id: str, name: str) -> File | None:
        rows = await self._all("select type, content from cloud.coding_preview_files where task_id = %s and name = %s", task_id, name)
        return (rows[0]["type"], bytes(rows[0]["content"])) if rows else None

    async def delete(self, task_id: str) -> None:
        await self._all("delete from cloud.coding_previews where task_id = %s", task_id)


class MemoryPreviewRepo:
    """Tests and local runs without a database."""

    def __init__(self) -> None:
        self.rows: dict[str, Preview] = {}
        self.files: dict[str, dict[str, File]] = {}

    async def save(self, task_id: str, pages: list[dict], files: dict[str, File]) -> None:
        self.rows[task_id], self.files[task_id] = Preview(task_id, pages), files

    async def get(self, task_id: str) -> Preview | None:
        return self.rows.get(task_id)

    async def by_token(self, token: str) -> Preview | None:
        return next((p for p in self.rows.values() if p.token == token and p.expires_at and p.expires_at > now()), None)

    async def set_link(self, task_id: str, token: str, expires_at: datetime) -> None:
        self.rows[task_id].token, self.rows[task_id].expires_at = token, expires_at

    async def file(self, task_id: str, name: str) -> File | None:
        return self.files.get(task_id, {}).get(name)

    async def delete(self, task_id: str) -> None:
        self.rows.pop(task_id, None)
        self.files.pop(task_id, None)


_repo: PreviewRepo | None = None


def use(repo: PreviewRepo | None) -> None:
    global _repo
    _repo = repo


def repo() -> PreviewRepo:
    if not _repo:
        raise KohdaError(501, "not_available", "Previews aren't available on this Kohda.")
    return _repo


def _clean(drawn: dict) -> tuple[list[dict], dict[str, File]]:
    """What submit.py handed over, with only what a preview is made of."""
    files: dict[str, File] = {}
    left = MAX_BYTES
    for name, f in (drawn.get("files") or {}).items():
        if not _NAME.fullmatch(str(name)) or not _TYPE.fullmatch(str(f.get("type"))):
            continue
        body = base64.b64decode(f["data"], validate=True)
        left -= len(body)
        if left < 0:
            break
        files[name] = (f["type"], body)
    pages: list[dict] = []
    for p in (drawn.get("pages") or [])[:MAX_PAGES]:
        body = str(p["html"]).encode()
        left -= len(body)
        if left < 0:
            break
        chat = p.get("chat") if isinstance(p.get("chat"), dict) else None
        offset = (chat or {}).get("offset")
        files[f"page-{len(pages)}.html"] = ("text/html", body)
        pages.append({"path": str(p["path"])[:300], "title": str(p.get("title") or "")[:200], "text": str(p.get("text") or "")[:20_000],
                      "chat": {"kind": "visitors" if chat.get("kind") == "visitors" else "panel", "id": str(chat.get("id") or "")[:80],
                               "offset": min(max(int(offset), 0), 2000) if isinstance(offset, int | float) else 20} if chat else None,
                      "sample": p.get("sample") is True})
    return pages, files


async def keep(task_id: str, drawn: Any) -> str:
    """Saves the preview that came with the work. Returns why there is none ("" when there is one)."""
    if not _repo:
        return ""
    await _repo.delete(task_id)  # never the one from before this work
    if not isinstance(drawn, dict) or not drawn.get("pages"):
        return str((drawn or {}).get("note") or "")[:300] if isinstance(drawn, dict) else ""
    try:
        pages, files = _clean(drawn)
        if pages:
            await _repo.save(task_id, pages, files)
            return ""
    except (binascii.Error, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        log.warning("the preview of task %s can't be read", task_id, exc_info=True)
    return "The preview couldn't be read."


async def pages(task_id: str) -> list[dict]:
    found = await _repo.get(task_id) if _repo else None
    return found.pages if found else []


async def link(task_id: str) -> dict | None:
    """The preview's short link: {url, expiresAt}. The same one while it has time left, else a new one."""
    found = await repo().get(task_id)
    if not found:
        return None
    token, until = found.token, found.expires_at
    if not token or not until or until - now() < FRESH:
        token, until = secrets.token_urlsafe(12), now() + LIVES
        await repo().set_link(task_id, token, until)
    return {"url": f"{settings().web_url.rstrip('/')}/preview/{token}", "expiresAt": until.isoformat()}


async def end(task_id: str) -> None:
    """Approved, rejected, cancelled or being changed: the preview and its link are gone."""
    if _repo:
        await _repo.delete(task_id)
