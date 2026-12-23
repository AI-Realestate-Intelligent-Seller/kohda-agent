"""Where the person's files live: the ones they attach, and the ones Kohda makes for them (sandbox files).

The engine asks this module, never a specific app:
  read(caller, upload_id, purpose, max_bytes)   the bytes of an attached file ("up:…" ids)
  save(caller, name, mime, data)                keep a file Kohda made; {id, name, mimeType, size}

Hub mode (HubUploads, the default): the Hub's backend keeps them (GET /assistant/uploads/:id/content|file and
POST /assistant/files, as the person). Cloud mode puts CloudUploads (cloud/uploads.py) in place at startup.
"""

from __future__ import annotations

import base64
from typing import Literal, Protocol

from kohda.core.caller import Caller
from kohda.hub import client as hub_api

Purpose = Literal["image", "document"]


class Uploads(Protocol):
    async def read(self, caller: Caller, upload_id: str, purpose: Purpose, max_bytes: int) -> tuple[bytes, str] | None: ...
    async def save(self, caller: Caller, name: str, mime: str, data: bytes) -> dict | None: ...


class HubUploads:
    async def read(self, caller: Caller, upload_id: str, purpose: Purpose, max_bytes: int) -> tuple[bytes, str] | None:
        what = "content" if purpose == "image" else "file"
        return await hub_api.get_bytes(caller, f"/assistant/uploads/{upload_id.removeprefix('up:')}/{what}", max_bytes)

    async def save(self, caller: Caller, name: str, mime: str, data: bytes) -> dict | None:
        saved = await hub_api.post_json(caller, "/assistant/files", {"name": name, "mimeType": mime, "data": base64.b64encode(data).decode()})
        return saved if isinstance(saved, dict) and str(saved.get("id", "")).startswith("up:") else None


_current: Uploads = HubUploads()


def uploads() -> Uploads:
    return _current


def use(store: Uploads) -> None:
    """Swap where files live (cloud mode at startup; tests)."""
    global _current
    _current = store
