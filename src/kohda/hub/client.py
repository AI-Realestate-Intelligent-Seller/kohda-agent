"""Calls to the app's own API as the person asking, so they get exactly the access they have in the app."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from kohda.agent_folder.skills import agent
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.trace import took, traced

log = logging.getLogger("kohda.hub")

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=False)
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


SLOW = {"/assistant/audio": 220.0}
"""Calls that take longer than the usual minute (composing a song), in seconds."""


@traced(what="call the app's API as the person; returns (ok, text for Claude)", body="the JSON to send (None for a GET)")
async def call(caller: Caller, method: str, path: str, body: Any = None) -> tuple[bool, str]:
    """(ok, text for the model). Errors come back as plain sentences, never raised."""
    a = agent()
    url = settings().api_url.rstrip("/") + a.api_prefix + path
    headers = {"Accept": "application/json", **{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    began = time.perf_counter()
    try:
        res = await client().request(method, url, headers=headers, json=body if method != "GET" else None,
                                     **({"timeout": httpx.Timeout(SLOW[path], connect=10.0)} if path in SLOW else {}))
    except httpx.TimeoutException:
        log.warning("app %s %s timed out  %s", method, path, took(began))
        return False, f"{a.App} took too long to answer. It may still be working; check again in a minute."
    except httpx.HTTPError as error:
        log.warning("app %s %s unreachable: %s", method, path, error.__class__.__name__)
        return False, f"Couldn't reach {a.app}: {error.__class__.__name__}."
    log.info("app %s %s → %s  %s", method, path, res.status_code, took(began))
    try:
        data = res.json()
    except ValueError:
        data = None
    if res.status_code >= 400:
        err = data.get("error") if isinstance(data, dict) else None
        message = (err or {}).get("message") if isinstance(err, dict) else None
        details = (err or {}).get("details") if isinstance(err, dict) else None
        text = f"{a.App} refused this ({res.status_code}): {message or res.reason_phrase}"
        if details:
            text += f"\nDetails: {compact(details, 2000)}"
        return False, text
    if data is None:
        return True, "Done (no details returned)." if method != "GET" else "(empty)"
    return True, compact(data)


@traced
async def get_json(caller: Caller, path: str, timeout: float = 5.0) -> Any | None:
    """A GET's whole answer for Kohda's own use (see chat/about.py), or None if it didn't work. Never raised."""
    a = agent()
    headers = {"Accept": "application/json", **{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    try:
        began = time.perf_counter()
        res = await client().get(settings().api_url.rstrip("/") + a.api_prefix + path, headers=headers, timeout=timeout)
        log.info("app GET %s → %s  %s", path, res.status_code, took(began))
        return res.json() if res.status_code == 200 else None
    except (httpx.HTTPError, ValueError) as error:
        log.warning("app GET %s failed: %s", path, error.__class__.__name__)
        return None


@traced
async def post_json(caller: Caller, path: str, body: Any, timeout: float = 60.0) -> Any | None:
    """A POST's whole answer for Kohda's own use (handing over sandbox files), or None if it didn't work. Never raised."""
    a = agent()
    headers = {"Accept": "application/json", **{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    try:
        began = time.perf_counter()
        res = await client().post(settings().api_url.rstrip("/") + a.api_prefix + path, headers=headers, json=body, timeout=timeout)
        log.info("app POST %s → %s  %s", path, res.status_code, took(began))
        if res.status_code >= 300:
            log.warning("app POST %s refused: %s", path, res.text[:300])
            return None
        return res.json()
    except (httpx.HTTPError, ValueError) as error:
        log.warning("app POST %s failed: %s", path, error.__class__.__name__)
        return None


@traced
async def get_bytes(caller: Caller, path: str, max_bytes: int, timeout: float = 30.0) -> tuple[bytes, str] | None:
    """A file from the app as the person ((bytes, content type)), or None if it didn't work or is too big."""
    a = agent()
    headers = {**{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    try:
        async with client().stream("GET", settings().api_url.rstrip("/") + a.api_prefix + path, headers=headers, timeout=timeout) as res:
            log.info("app GET %s (file) → %s", path, res.status_code)
            if res.status_code != 200 or int(res.headers.get("content-length") or 0) > max_bytes:
                return None
            data = bytearray()
            async for chunk in res.aiter_bytes():
                data += chunk
                if len(data) > max_bytes:
                    return None
            return bytes(data), res.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
    except httpx.HTTPError:
        return None


# ---- Shrinking results: keep what helps answer, drop secrets and bulk ----

SECRET = re.compile(r"(token|secret|password|hash|apikey|api_key|signature|cookie|credential)", re.I)
MAX_TEXT = 40_000


def _trim(value: Any, depth: int = 0) -> Any:
    if isinstance(value, dict):
        return {k: _trim(v, depth + 1) for k, v in value.items() if not SECRET.search(k) and v is not None and v != ""}
    if isinstance(value, list):
        cap = 100 if depth <= 1 else 25 if depth < 3 else 10  # the answer's own list ([…] or {items: […]}), then nested ones
        items = [_trim(v, depth + 1) for v in value[:cap]]
        if len(value) > cap:
            items.append(f"… {len(value) - cap} more not shown")
        return items
    if isinstance(value, str):
        # A link that is the answer itself ({status, url}: a file, a sign-in page, or an app path such as a file's
        # /api/v1/documents/… preview and download links with their signed token) is kept whole so it can go on a
        # button; links inside lists are bulk.
        if depth <= 1 and value.startswith(("https://", "/")) and len(value) <= 2000:
            return value
        if len(value) > 120 and " " not in value:
            return "(long value omitted)"
        return value if len(value) <= 400 else value[:400] + "…"
    return value


def compact(value: Any, limit: int = MAX_TEXT) -> str:
    text = json.dumps(_trim(value), ensure_ascii=False, separators=(",", ":"), default=str)
    return text if len(text) <= limit else text[:limit] + "… (cut: ask for something narrower)"
