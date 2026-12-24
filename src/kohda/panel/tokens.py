"""The app's word for who is signed in: a JWT (HS256) its own server signs with the panel's secret.

  {"sub": "<the person's id in the app>", "name": "...", "email": "...", "role": "agent",
   "aud": "<the panel's public id>", "exp": <unix time, at most 10 minutes ahead>, "iat": <unix time>}

Any JWT library makes one (jsonwebtoken, PyJWT, jose…). Kohda checks the signature, the audience and the expiry."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

MAX_LIFETIME = 3600  # a token that claims to last longer than this is refused
LEEWAY = 60  # clock difference allowed


class BadToken(Exception):
    pass


@dataclass(frozen=True)
class AppUser:
    external_id: str
    name: str
    email: str
    role: str
    email_verified: bool = False  # the email came from whoever vouched for the person, not from the page


def _b64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def sign(claims: dict, secret: str) -> str:
    """For tests and the settings page's example: what the app's server does."""
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    head = enc(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = enc(json.dumps(claims).encode())
    mac = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{enc(mac)}"


def verify(token: str, secret: str, audience: str) -> AppUser:
    try:
        head, body, mac = token.split(".")
        header, claims = json.loads(_b64(head)), json.loads(_b64(body))
        given = _b64(mac)
    except (ValueError, json.JSONDecodeError) as e:
        raise BadToken("The token isn't a JWT.") from e
    if header.get("alg") != "HS256":
        raise BadToken("The token must be signed with HS256.")
    want = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(want, given):
        raise BadToken("The token's signature doesn't match this panel's secret.")
    now = time.time()
    exp, iat = claims.get("exp"), claims.get("iat", now)
    if not isinstance(exp, int | float) or exp < now - LEEWAY:
        raise BadToken("The token has expired.")
    if exp - (iat if isinstance(iat, int | float) else now) > MAX_LIFETIME:
        raise BadToken("The token lasts too long (an hour at most; 10 minutes is best).")
    aud = claims.get("aud")
    if aud != audience and not (isinstance(aud, list) and audience in aud):
        raise BadToken("The token is for another panel (aud).")
    sub = str(claims.get("sub") or "").strip()
    if not sub or len(sub) > 200:
        raise BadToken("The token has no user id (sub).")
    return AppUser(external_id=sub, name=str(claims.get("name") or "")[:200].strip() or "Guest",
                   email=str(claims.get("email") or "")[:320].strip(), role=str(claims.get("role") or "").strip().lower()[:40],
                   email_verified=bool(str(claims.get("email") or "").strip()))
