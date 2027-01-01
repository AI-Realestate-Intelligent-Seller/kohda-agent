"""One HTTP client for the connector tools (tests swap in a mock transport), and calling an API as the person."""

from __future__ import annotations

import json
from typing import Any

import httpx

from kohda.cloud import connections
from kohda.core.errors import KohdaError

MAX_TEXT = 30_000  # characters of one tool result

_http: httpx.AsyncClient | None = None


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
    return _http


def use_http(client: httpx.AsyncClient | None) -> None:
    global _http
    _http = client


class ToolError(Exception):
    """What to tell the model when a call didn't work (it explains it to the person)."""


async def call(caller: Any, provider: str, method: str, url: str, *, account: str | None = None, second: bool = False,
               **kw: Any) -> httpx.Response:
    """The request with the person's token (the named account's, or the app's default). A Google or Microsoft token that
    stopped working is refreshed once. `second`: with Lob's live key."""
    extra = kw.pop("headers", {})
    for attempt in (1, 2):
        try:
            token = await connections.access_token(caller, provider, account=account, force_refresh=attempt == 2,
                                                   **({"second": True} if second else {}))
        except KohdaError as e:
            raise ToolError(f"{e.message} (Offer connect_account.)") from e
        if not token:
            raise ToolError(f"{connections.LABELS[provider]}'s live key isn't connected. They add it by connecting again (connect_account).")
        headers = {**connections.auth_headers(provider, token), **extra}
        try:
            res = await http().request(method, url, headers=headers, **kw)
        except httpx.HTTPError as e:
            if method != "GET" and provider != "lob" and not isinstance(e, httpx.ConnectError):
                # It may have arrived: never tell them to just repeat it. (Lob tries again by itself, safely: lob.py.)
                raise ToolError(f"{connections.LABELS[provider]} didn't answer in time, so this may or may not have gone through. "
                                "Check there before trying again.") from e
            raise ToolError(f"Couldn't reach {connections.LABELS[provider]}: {e.__class__.__name__}. Try again.") from e
        google = connections.is_google(provider)
        if res.status_code == 401 and (google or connections.is_microsoft(provider) or provider == "dotloop") and attempt == 1:
            continue
        if res.status_code == 401 or (res.status_code == 403 and connections.APPS[provider].kind == "key" and provider != "lob"):
            # (Lob says 403 for a missing payment method.)
            raise ToolError(f"{connections.LABELS[provider]} no longer accepts this connection. Ask the person to connect "
                            "again (connect_account).")
        if res.status_code == 429:
            raise ToolError(f"{connections.LABELS[provider]} says too many requests right now. Wait a minute, then try "
                            "again with fewer calls.")
        if res.status_code == 403 and google and "insufficient" in res.text.lower():
            name = connections.LABELS[provider]
            raise ToolError(f"The {name} connection doesn't allow this. Ask the person to connect {name} again and "
                            "tick every box on Google's screen (connect_account).")
        if res.status_code == 403 and google and "has not been used" in res.text.lower():
            raise ToolError("This Google API isn't turned on in Kohda's Google Cloud project yet (an admin enables it "
                            "in Google Cloud › APIs & Services).")
        if res.status_code == 400 and provider == "gmail" and connections.no_mailbox(res.text):
            raise ToolError(f"{connections.NO_MAILBOX} (Offer connect_account.)")
        if res.status_code == 403 and provider == "onedrive" and method != "GET":  # connected before Kohda could write there
            raise ToolError("The OneDrive connection doesn't allow changes. Ask the person to connect OneDrive again (connect_account).")
        return res
    raise AssertionError("unreachable")


def fail(res: httpx.Response, what: str) -> ToolError:
    try:
        body = res.json()
        message = (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else body.get("message")
    except ValueError:
        message = res.text[:200]
    return ToolError(f"{what} failed (HTTP {res.status_code}): {str(message or '')[:300]}")


def text(value: Any) -> str:
    out = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return out if len(out) <= MAX_TEXT else out[:MAX_TEXT] + "\n… (cut off: ask for less, or a narrower search)"
