"""What a person can do with a chat besides asking: bookmark it or one of its answers, archive it, download it, share it."""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from starlette.background import BackgroundTask

from kohda.agent_folder.skills import agent
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.core.trace import traced
from kohda.storage.store import now
from kohda.storage.uploads import uploads

log = logging.getLogger("kohda.chat")

FILE_BYTES = 25 * 1024 * 1024
ZIP_BYTES = 200 * 1024 * 1024  # all files of one download


def snippet(text: str) -> str:
    """An answer's first words, without its Markdown."""
    plain = " ".join(re.sub(r"[*_`#>|]+|\]\([^)]*\)|\[", " ", text).split())
    return plain if len(plain) <= 100 else plain[:97].rstrip() + "…"


def file_name(name: str, fallback: str = "file") -> str:
    """Safe inside a ZIP on every system: no folders, no control characters, nothing Windows refuses."""
    safe = " ".join(re.sub(r'[\x00-\x1f<>:"/\\|?*]', " ", name).split()).strip(". ")
    if len(safe) > 100:
        stem, dot, ext = safe.rpartition(".")
        safe = f"{stem[:90]}{dot}{ext}" if dot and len(ext) <= 8 else safe[:100]
    return safe or fallback


def _files(message: dict) -> list[dict]:
    return [*message.get("images", []), *message.get("files", [])]


def transcript(title: str, messages: list[dict], kept: dict[str, str]) -> str:
    """The chat as plain text. `kept`: file id → its name in the ZIP."""
    parts = [f"{title}\n{'=' * min(len(title), 80)}"]
    for m in messages:
        who = "You" if m["role"] == "user" else agent().name
        when = datetime.fromisoformat(m["at"]).strftime("%-d %b %Y, %H:%M") if m.get("at") else ""
        files = [f"  - {'files/' + kept[f['id']] if f.get('id') in kept else f['name'] + ' (not included)'}" for f in _files(m)]
        sources = [f"  - {s['title']}: {s['url']}" for s in m.get("sources", [])]
        if not (m["text"].strip() or files):
            continue
        lines = [f"{who}{f' ({when})' if when and m['role'] == 'user' else ''}:", m["text"].strip()]
        lines += ["", "Files:", *files] if files else []
        lines += ["", "Sources:", *sources] if sources else []
        parts.append("\n".join(lines))
    return f"\n\n{'-' * 40}\n\n".join(parts) + "\n"


class Keeping:
    """Part of ChatService."""

    store: Any

    @staticmethod
    def summary(row: dict) -> dict:
        return {"id": row["id"], "title": row["title"], "updatedAt": row["updated_at"].isoformat(),
                "bookmarked": bool(row["bookmarked_at"]), "archived": bool(row["archived_at"])}

    @traced(what="bookmark or archive the chat")
    async def keep(self, caller: Caller, thread_id: str, bookmarked: bool | None, archived: bool | None) -> dict:
        await self._own(caller, thread_id)  # type: ignore[attr-defined]
        changes = {key: now() if on else None for key, on in (("bookmarked_at", bookmarked), ("archived_at", archived)) if on is not None}
        if changes:
            await self.store.update_thread(thread_id, **changes)
        return self.summary(await self._own(caller, thread_id))  # type: ignore[attr-defined]

    @traced(what="bookmark one answer")
    async def mark(self, caller: Caller, thread_id: str, message_id: str, on: bool) -> dict:
        chat = await self.thread(caller, thread_id)  # type: ignore[attr-defined]
        answer = next((m for m in chat["messages"] if m["role"] == "assistant" and m.get("id") == message_id), None)
        if on and not answer:
            raise KohdaError(404, "not_found", "That answer isn't in this chat any more.")
        marks = [m for m in (await self._own(caller, thread_id))["marks"] if m["id"] != message_id]  # type: ignore[attr-defined]
        if on and answer:
            words = snippet(answer["text"]) or next((f["name"] for f in _files(answer)), "Answer")
            marks.append({"id": message_id, "text": words, "at": now().isoformat()})
        await self.store.update_thread(thread_id, marks=marks)
        return {"bookmarked": on}

    async def marked_answers(self, caller: Caller) -> list[dict]:
        found = [(m["at"], {"threadId": t["id"], "id": m["id"], "text": m["text"], "title": t["title"]})
                 for t in await self.store.marked_threads(caller.id) for m in t["marks"]]
        return [view for _, view in sorted(found, key=lambda f: f[0], reverse=True)]

    @traced(what="the chat as a ZIP: chat.txt and its files")
    async def download(self, caller: Caller, thread_id: str) -> tuple[str, str, BackgroundTask]:
        """(the ZIP's path, its name, what deletes it once it's sent)"""
        chat = await self.thread(caller, thread_id)  # type: ignore[attr-defined]
        folder = file_name(chat["title"][:60], "Chat")
        kept: dict[str, str] = {}
        names: set[str] = {""}
        total = 0
        with tempfile.NamedTemporaryFile(prefix="kohda-chat-", suffix=".zip", delete=False) as out:
            path = Path(out.name)
        try:
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
                for f in [f for m in chat["messages"] for f in _files(m)]:
                    if not f.get("id") or f["id"] in kept:
                        continue
                    found = await self._bytes(caller, f["id"])
                    if not found or total + len(found) > ZIP_BYTES:
                        continue
                    total += len(found)
                    kept[f["id"]] = name = _free(file_name(f["name"]), names)
                    await asyncio.to_thread(pack.writestr, f"{folder}/files/{name}", found)
                # the mark at the start lets every Windows program read it as UTF-8
                pack.writestr(f"{folder}/chat.txt", transcript(chat["title"], chat["messages"], kept).encode("utf-8-sig"))
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return str(path), f"{folder}.zip", BackgroundTask(path.unlink, missing_ok=True)

    @staticmethod
    async def _bytes(caller: Caller, file_id: str) -> bytes | None:
        try:
            found = await uploads().read(caller, file_id, "document", FILE_BYTES)
        except Exception as error:  # one file that can't be read never stops the download: chat.txt says it's missing
            log.warning("a chat's file couldn't be read for its download: %s", type(error).__name__)
            return None
        return found[0] if found else None

    # ---------------------------------------------------------------- the share link (cloud/routes/shared.py)

    @traced(what="make or renew the chat's share link: a copy of the chat as it is now")
    async def share(self, caller: Caller, thread_id: str, who: str) -> dict:
        chat = await self.thread(caller, thread_id)  # type: ignore[attr-defined]
        messages = [seen for m in chat["messages"] if (seen := shared_message(m))]
        if not messages:
            raise KohdaError(400, "empty", "There's nothing to share in this chat yet.")
        await self.store.save_share({"id": secrets.token_urlsafe(24), "thread_id": thread_id, "user_id": caller.id, "project_id": caller.panel_project,
                                     "who": who, "title": chat["title"], "messages": messages})
        return await self.store.share_of(thread_id)

    async def shared_now(self, caller: Caller, thread_id: str) -> dict | None:
        await self._own(caller, thread_id)  # type: ignore[attr-defined]
        return await self.store.share_of(thread_id)

    async def unshare(self, caller: Caller, thread_id: str) -> None:
        await self._own(caller, thread_id)  # type: ignore[attr-defined]
        await self.store.delete_share(thread_id)


def shared_message(m: dict) -> dict | None:
    """Only what others may see: the words, the pages they came from, and the files Kohda made. Files the person attached
    by name only; no steps (which of their apps was read), buttons, tasks or waiting changes."""
    if m["role"] == "user":
        return {"role": "user", "text": m["text"], "files": [{"name": f["name"], "mimeType": f["mimeType"]} for f in m.get("files", [])]}
    seen = {"role": "assistant", "text": m["text"], "sources": m.get("sources", []),
            **{key: [{k: f[k] for k in ("id", "name", "mimeType")} for f in m.get(key, []) if f.get("id")] for key in ("images", "files")}}
    return seen if m["text"].strip() or seen["images"] or seen["files"] else None


def _free(name: str, taken: set[str]) -> str:
    """The name, or "name (2).ext" when the ZIP has it already (Windows doesn't tell A from a)."""
    stem, dot, ext = name.rpartition(".")
    if not stem:
        stem, dot, ext = name, "", ""
    n, free = 1, name
    while free.lower() in taken:
        n += 1
        free = f"{stem} ({n}){dot}{ext}"
    taken.add(free.lower())
    return free
