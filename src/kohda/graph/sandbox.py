"""The sandbox: Anthropic's code execution tool. Claude runs code in a short-lived Anthropic container (Linux, Python,
no internet) within a model call, the same container the web tools' filtering uses.

Lifecycle, for each reply that ran code:
  1. create  the container is made by Anthropic on first use; its id goes back with later requests while it lives
             (builder.answer), so one question's steps share it.
  2. run     Claude's code runs there (bash_code_execution / text_editor_code_execution blocks in the reply).
  3. deliver each file the code wrote comes back as an Anthropic file id: Kohda downloads it and saves it as the person's
             chat upload (POST /assistant/files, as them), so the chat shows, plays and downloads it.
  4. delete  Anthropic's copies are deleted once the container has expired (the history stops sending the blocks that
             name them then; see web.for_model), and with the chat. The container itself is wiped by Anthropic when it
             expires (about an hour after its last use); there is no call to delete it sooner."""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
from datetime import UTC, datetime
from typing import Any

import anthropic
from langchain_core.messages import AIMessage

from kohda.attachments.images import client as anthropic_client
from kohda.attachments.images import forget
from kohda.core.caller import Caller
from kohda.hub import client as hub_api

log = logging.getLogger("kohda")

CODE_TOOL = "code_execution_20260521"
CODE_NAMES = ("bash_code_execution", "text_editor_code_execution")  # what Claude calls inside the sandbox
MAX_FILES = 10  # handed over per reply
MAX_BYTES = 8 * 1024**2  # what the app takes per file (POST /assistant/files)
FILES_PATH = "/assistant/files"


def code_tool() -> dict[str, Any]:
    return {"type": CODE_TOOL, "name": "code_execution"}


def ran_sandbox(message: Any) -> bool:
    """Claude ran its own code in this reply (not only the web tools' filtering)."""
    blocks = message.content if isinstance(message, AIMessage) and isinstance(message.content, list) else []
    return any(isinstance(b, dict) and b.get("type") == "server_tool_use" and b.get("name") in CODE_NAMES for b in blocks)


def file_ids(message: AIMessage) -> list[str]:
    """Files the code wrote in this reply (Anthropic file ids), in order, once each."""
    found: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            if isinstance(v.get("file_id"), str) and str(v.get("type", "")).endswith("_output"):
                found.append(v["file_id"])
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for b in message.content if isinstance(message.content, list) else []:
        if isinstance(b, dict) and "code_execution" in str(b.get("type", "")) and str(b.get("type", "")).endswith("_tool_result"):
            walk(b.get("content"))
    return list(dict.fromkeys(found))


def _mime(name: str, given: str | None) -> str:
    guessed = mimetypes.guess_type(name)[0]
    return given if given and given != "application/octet-stream" else guessed or "application/octet-stream"


async def deliver(caller: Caller, message: AIMessage) -> list[dict]:
    """Copy this reply's sandbox files into the person's chat uploads. Each entry: {"fileId", and either "upload"
    {id, name, mimeType, size} or "failed" (a reason)}. Never raises."""
    out: list[dict] = []
    for fid in file_ids(message)[:MAX_FILES]:
        try:
            meta = await anthropic_client().files.retrieve_metadata(fid)
            name = (meta.filename or "file").rsplit("/", 1)[-1] or "file"
            if (meta.size_bytes or 0) > MAX_BYTES:
                out.append({"fileId": fid, "name": name, "failed": "too big (8 MB max)"})
                continue
            data = await (await anthropic_client().files.download(fid)).read()
        except anthropic.APIError as error:
            log.warning("sandbox file %s couldn't be read from Anthropic: %s", fid, error)
            out.append({"fileId": fid, "name": "file", "failed": "couldn't be copied"})
            continue
        if len(data) > MAX_BYTES:
            out.append({"fileId": fid, "name": name, "failed": "too big (8 MB max)"})
            continue
        saved = await hub_api.post_json(caller, FILES_PATH, {"name": name, "mimeType": _mime(name, meta.mime_type),
                                                             "data": base64.b64encode(data).decode()})
        if isinstance(saved, dict) and str(saved.get("id", "")).startswith("up:"):
            out.append({"fileId": fid, "upload": {k: saved[k] for k in ("id", "name", "mimeType", "size") if k in saved}})
        else:
            out.append({"fileId": fid, "name": name, "failed": "couldn't be saved"})
    if out:
        log.info("sandbox: %d file(s) handed over, %d failed", sum(1 for f in out if "upload" in f), sum(1 for f in out if "failed" in f))
    return out


_pending: set[asyncio.Task] = set()


def delete_after(ids: list[str], expires: datetime | None) -> None:
    """Delete Anthropic's copies once the container has expired (a little after, so no request still names them).
    Best effort: if Kohda restarts first, they're deleted with the chat."""
    if not ids:
        return
    wait = max(0.0, ((expires or datetime.now(UTC)) - datetime.now(UTC)).total_seconds()) + 60

    async def later() -> None:
        await asyncio.sleep(wait)
        await forget(ids)
        log.info("sandbox: deleted %d file(s) from Anthropic", len(ids))

    task = asyncio.create_task(later())
    _pending.add(task)
    task.add_done_callback(_pending.discard)


def chat_file_ids(messages: list[Any]) -> list[str]:
    """Every sandbox file id a chat's replies handed over (deleted with the chat)."""
    return [f["fileId"] for m in messages if isinstance(m, AIMessage) for f in m.additional_kwargs.get("sandboxFiles", [])]
