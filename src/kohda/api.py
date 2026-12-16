"""Calls to the app's own API as the person asking, so they get exactly the access they have in the app."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import settings
from .skills import agent


@dataclass(frozen=True)
class Caller:
    """The signed-in person, as the Node backend vouched for them, and the headers that act as them."""

    id: str
    name: str
    email: str
    role: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    # Where the question came from, as Node reports it: web (the Hub chat), slack_dm, slack_channel (others can read the
    # answer) or coding. Decides what knowledge and memory may be used (rag/access.py).
    channel: str = "web"
    # Languages they chose in the Hub (Settings › Profile), main one first. ("en",) = the default: no extra rule.
    languages: tuple[str, ...] = ("en",)

    @property
    def is_staff(self) -> bool:
        return self.role in agent().staff_roles

    @property
    def is_admin(self) -> bool:
        return self.role in agent().admin_roles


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


async def call(caller: Caller, method: str, path: str, body: Any = None) -> tuple[bool, str]:
    """(ok, text for the model). Errors come back as plain sentences, never raised."""
    a = agent()
    url = settings().api_url.rstrip("/") + a.api_prefix + path
    headers = {"Accept": "application/json", **{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    try:
        res = await client().request(method, url, headers=headers, json=body if method != "GET" else None)
    except httpx.TimeoutException:
        return False, f"{a.App} took too long to answer. It may still be working; check again in a minute."
    except httpx.HTTPError as error:
        return False, f"Couldn't reach {a.app}: {error.__class__.__name__}."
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


async def get_json(caller: Caller, path: str, timeout: float = 5.0) -> Any | None:
    """A GET's whole answer for Kohda's own use (see about.py), or None if it didn't work. Never raised."""
    a = agent()
    headers = {"Accept": "application/json", **{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    try:
        res = await client().get(settings().api_url.rstrip("/") + a.api_prefix + path, headers=headers, timeout=timeout)
        return res.json() if res.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


async def get_bytes(caller: Caller, path: str, max_bytes: int, timeout: float = 30.0) -> tuple[bytes, str] | None:
    """A file from the app as the person ((bytes, content type)), or None if it didn't work or is too big."""
    a = agent()
    headers = {**{k: v for k, v in caller.headers.items() if k in a.forward_headers}}
    try:
        async with client().stream("GET", settings().api_url.rstrip("/") + a.api_prefix + path, headers=headers, timeout=timeout) as res:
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
