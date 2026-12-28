"""Passwords (scrypt, from Python itself) and the 6-digit codes Kohda emails."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import secrets

from kohda.cloud.tokens import _key

N, R, P = 2**14, 8, 5  # about 16 MB and a fraction of a second each (OWASP's scrypt settings for small servers)
_slots = asyncio.Semaphore(4)  # at most this many at once: memory on a small server


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


async def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    async with _slots:
        key = await asyncio.to_thread(_scrypt, password, salt, N, R, P)
    return f"scrypt${N}${R}${P}${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}"


# Checked when there's no such account, so the answer takes as long either way.
_NOBODY = f"scrypt${N}${R}${P}${base64.b64encode(bytes(16)).decode()}${base64.b64encode(bytes(32)).decode()}"


async def check_password(password: str, stored: str | None) -> bool:
    _, n, r, p, salt, key = (stored or _NOBODY).split("$")
    async with _slots:
        got = await asyncio.to_thread(_scrypt, password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(got, base64.b64decode(key)) and stored is not None


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_code(code_id: str, code: str) -> str:
    """Keyed with Kohda's own secret: six digits alone could be guessed from a plain hash."""
    return hmac.new(_key(), f"code:{code_id}:{code}".encode(), hashlib.sha256).hexdigest()
