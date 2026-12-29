"""Session tokens (random, only their hash is stored) and the signed state that carries a sign-in through Google or
GitHub and back (so a callback can't be forged or replayed from another browser)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from kohda.core.config import settings

STATE_SECONDS = 600  # a sign-in must come back within 10 minutes


def new_session_token() -> tuple[str, str]:
    """(token for the cookie, hash for the database)."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _key() -> bytes:
    secret = settings().session_secret
    if not secret:
        raise RuntimeError("KOHDA_SESSION_SECRET is required in cloud mode.")
    return hashlib.sha256(b"kohda-cloud-state:" + secret.encode()).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_state(data: dict[str, Any]) -> str:
    body = _b64(json.dumps({**data, "at": int(time.time())}, separators=(",", ":")).encode())
    return body + "." + _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())


def read_state(state: str, seconds: int = STATE_SECONDS) -> dict[str, Any] | None:
    """The signed data, or None when it was changed, isn't ours, or is too old."""
    body, _, mac = state.partition(".")
    if not body or not mac:
        return None
    try:
        good = hmac.compare_digest(_unb64(mac), hmac.new(_key(), body.encode(), hashlib.sha256).digest())
        data = json.loads(_unb64(body)) if good else None
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or time.time() - int(data.get("at", 0)) > seconds:
        return None
    return data


def safe_next(path: str | None) -> str:
    """Where to land after signing in: a path in the web app only (never another site)."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path[:500]
