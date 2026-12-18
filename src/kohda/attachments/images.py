"""Images the person attaches, shown to Claude.

Each one is fetched from the app as the person (their own upload only), turned upright and made small enough
(MAX_SIDE, Claude's formats), uploaded once to Anthropic's Files API, and put in the question by its file id. So the
saved chat stays small, and later requests send the same block again (the request only grows; the prompt cache holds).
The files are deleted with the chat (forget).
"""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Any

import anthropic

from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.trace import traced
from kohda.hub import client as hub_api

log = logging.getLogger("kohda")

MAX_SIDE = 1568  # Claude reads up to this long side at full detail; bigger only costs more (about 1,600 tokens here)
MAX_BYTES = 30 * 1024 * 1024  # what Kohda fetches at most
READABLE = {"image/jpeg", "image/png", "image/gif", "image/webp"}  # what Claude takes as is
SEND_AS_IS = 3_500_000  # under Claude's 5 MB, with room

_client: anthropic.AsyncAnthropic | None = None


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings().anthropic_api_key)
    return _client


def is_image(attachment: dict) -> bool:
    return str(attachment.get("mimeType", "")).startswith("image/") and "svg" not in str(attachment.get("mimeType"))


def fit(data: bytes, mime: str) -> tuple[bytes, str] | None:
    """The image as Claude takes it: upright, at most MAX_SIDE, in a format it reads. None if it isn't an image."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as raw:
            animated = getattr(raw, "is_animated", False)
            small = max(raw.size) <= MAX_SIDE and len(data) <= SEND_AS_IS
            oriented = (raw.getexif() or {}).get(0x0112, 1) in (None, 1)
            if mime in READABLE and small and (oriented or animated):
                return data, mime
            image = ImageOps.exif_transpose(raw)
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                image.save(out, "PNG", optimize=True)
                return out.getvalue(), "image/png"
            image.convert("RGB").save(out, "JPEG", quality=88)
            return out.getvalue(), "image/jpeg"
    except (UnidentifiedImageError, OSError, ValueError):
        return None


@traced
async def upload(name: str, data: bytes, mime: str) -> str:
    """Anthropic file id (kept until the chat is deleted)."""
    meta = await client().files.upload(file=(name, data, mime))
    return meta.id


@traced
async def look(caller: Caller, attachments: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """Content blocks showing the attached images to Claude, and {upload id: Anthropic file id} for those shown."""
    blocks: list[dict] = []
    shown: dict[str, str] = {}
    for a in attachments:
        if not is_image(a):
            continue
        name = str(a.get("name") or "image")
        got = await hub_api.get_bytes(caller, f"/assistant/uploads/{str(a['id']).removeprefix('up:')}/content", MAX_BYTES)
        fitted = await asyncio.to_thread(fit, got[0], got[1]) if got else None
        if not fitted:
            blocks.append({"type": "text", "text": f"[{name}: couldn't be shown to you (not an image you can read, or too big). Say so if it matters.]"})
            continue
        try:
            file_id = await upload(name, *fitted)
        except anthropic.APIError as error:
            log.warning("Couldn't hand an image to Claude: %s", error)
            blocks.append({"type": "text", "text": f"[{name}: couldn't be shown to you just now. Say so if it matters.]"})
            continue
        shown[str(a["id"])] = file_id
        blocks += [{"type": "text", "text": f"[{name} ({a['id']}):]"}, {"type": "image", "source": {"type": "file", "file_id": file_id}}]
    return blocks, shown


@traced
async def forget(file_ids: list[str]) -> None:
    """Deletes the chat's images from Anthropic (best effort: a missing one is fine)."""
    for file_id in file_ids:
        try:
            await client().files.delete(file_id)
        except anthropic.APIError as error:
            if getattr(error, "status_code", None) != 404:
                log.warning("Couldn't delete image %s from Anthropic: %s", file_id, error)


def made(result: Any) -> dict | None:
    """An image the app made for the person (POST /assistant/images answered), as the chat shows it."""
    if isinstance(result, dict) and result.get("image") and str(result.get("id", "")).startswith("up:"):
        return {"id": result["id"], "name": str(result.get("name") or "image"), "mimeType": str(result.get("mimeType") or "image/png")}
    return None
