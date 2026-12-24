"""The chat panel's sign-in check for apps that sign people in with a hosted service: Clerk, Auth0, Supabase or Firebase.

The app's page hands over the person's own session token from the service's SDK (window.KohdaPanel.token). Kohda
checks it with the service's public keys (its JWKS), so the app needs no server change and no new setting: the
shortcut for frontends without a backend of their own, or whose backend Kohda can't change.

Which service is trusted is pinned per panel (auth_issuer): from the "Add the chatbot" task when the code shows it,
else the first valid sign-in. The owner sees it in the panel settings and can reset it.

Signatures are checked here in plain Python (RS256 and ES256, verify only: nothing secret is handled), so Kohda needs
no crypto package."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

from kohda.panel.tokens import LEEWAY, AppUser, BadToken

PROVIDERS = ("clerk", "auth0", "supabase", "firebase")
LABELS = {"clerk": "Clerk", "auth0": "Auth0", "supabase": "Supabase", "firebase": "Firebase"}
FIREBASE_ISS = "https://securetoken.google.com/"
FIREBASE_KEYS = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
KEYS_FOR = 3600  # seconds a service's public keys are kept
_keys: dict[str, tuple[float, list[dict]]] = {}
_PLAIN_ROLES = {"authenticated", "anon", "service_role", "user"}  # Supabase's database roles aren't app roles


def _b64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def provider_of(iss: str) -> str | None:
    """Which hosted service signed a token, from its issuer."""
    u = urlsplit(iss)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host:
        return None
    if iss.startswith(FIREBASE_ISS):
        return "firebase"
    if host.endswith((".clerk.accounts.dev", ".clerk.com")) or host.startswith("clerk."):
        return "clerk"
    if host.endswith(".auth0.com"):
        return "auth0"
    if host.endswith(".supabase.co") and u.path.rstrip("/") == "/auth/v1":
        return "supabase"
    return None


def keys_url(iss: str, provider: str) -> str:
    return FIREBASE_KEYS if provider == "firebase" else iss.rstrip("/") + "/.well-known/jwks.json"


# ---------------------------------------------------------------- signatures (verify only)


def rsa_ok(jwk: dict, data: bytes, sig: bytes) -> bool:
    """RS256: RSASSA-PKCS1-v1_5 with SHA-256."""
    n, e = int.from_bytes(_b64(jwk["n"]), "big"), int.from_bytes(_b64(jwk["e"]), "big")
    k = (n.bit_length() + 7) // 8
    if k < 256 or len(sig) != k:  # 2048-bit keys at least
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(data).digest()
    want = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(pow(s, e, n).to_bytes(k, "big"), want)


# P-256
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_A = _P - 3
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
Point = tuple[int, int] | None


def ec_add(p1: Point, p2: Point) -> Point:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if p1 == p2:
        slope = (3 * x1 * x1 + _A) * pow(2 * y1, -1, _P) % _P
    else:
        slope = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (slope * slope - x1 - x2) % _P
    return x3, (slope * (x1 - x3) - y1) % _P


def ec_mul(k: int, point: Point) -> Point:
    out: Point = None
    while k:
        if k & 1:
            out = ec_add(out, point)
        point = ec_add(point, point)
        k >>= 1
    return out


def ec_ok(jwk: dict, data: bytes, sig: bytes) -> bool:
    """ES256: ECDSA on P-256 with SHA-256; the signature is r ‖ s, 32 bytes each."""
    if jwk.get("crv") != "P-256" or len(sig) != 64:
        return False
    q = (int.from_bytes(_b64(jwk["x"]), "big"), int.from_bytes(_b64(jwk["y"]), "big"))
    if not (0 <= q[0] < _P and 0 <= q[1] < _P) or (q[1] ** 2 - q[0] ** 3 - _A * q[0] - _B) % _P:
        return False  # not on the curve
    r, s = int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")
    if not (0 < r < _N and 0 < s < _N):
        return False
    e = int.from_bytes(hashlib.sha256(data).digest(), "big")
    w = pow(s, -1, _N)
    found = ec_add(ec_mul(e * w % _N, _G), ec_mul(r * w % _N, q))
    return found is not None and found[0] % _N == r


# ---------------------------------------------------------------- the check


async def _fetch_keys(url: str, *, fresh: bool = False) -> list[dict]:
    import httpx

    kept = _keys.get(url)
    if kept and not fresh and time.monotonic() - kept[0] < KEYS_FOR:
        return kept[1]
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
            res = await client.get(url, headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise BadToken(f"Couldn't read the sign-in service's keys ({type(e).__name__}).") from e
    if res.status_code != 200:
        raise BadToken(f"The sign-in service's keys aren't there (HTTP {res.status_code}).")
    keys = [k for k in (res.json() or {}).get("keys") or [] if isinstance(k, dict)]
    _keys[url] = (time.monotonic(), keys)
    return keys


def _role(claims: dict) -> str:
    """The person's role in the app, from where these services usually put it."""
    found: Any = None
    for key in ("role", "org_role", "app_role", "user_role"):
        if claims.get(key) and str(claims[key]).lower() not in _PLAIN_ROLES:
            found = claims[key]
            break
    if not found:
        for box in ("metadata", "public_metadata", "publicMetadata", "app_metadata", "custom_claims"):
            if isinstance(claims.get(box), dict) and claims[box].get("role"):
                found = claims[box]["role"]
                break
    if not found:  # Auth0: namespaced claims like https://app.example.com/roles
        found = next((v for k, v in claims.items() if re.search(r"/roles?$", k) and v), None)
    if isinstance(found, list):
        found = found[0] if found else ""
    role = str(found or "").strip().lower().removeprefix("org:")[:40]
    return "" if role in _PLAIN_ROLES else role


async def verify(token: str, provider: str, issuer: str, origins: list[str]) -> tuple[AppUser, str]:
    """The person a hosted service's token is for, and its issuer. `issuer` is the pinned one ("" = not yet)."""
    try:
        head, body, mac = token.split(".")
        header, claims, sig = json.loads(_b64(head)), json.loads(_b64(body)), _b64(mac)
    except (ValueError, json.JSONDecodeError) as e:
        raise BadToken("The sign-in token isn't a JWT.") from e
    if not isinstance(claims, dict) or not isinstance(header, dict):
        raise BadToken("The sign-in token isn't a JWT.")
    iss = str(claims.get("iss") or "")
    alg = header.get("alg")
    if issuer and iss != issuer:
        raise BadToken("The sign-in comes from another sign-in service than this app's.")
    found = provider_of(iss)
    if not issuer and found != provider and not (provider == "auth0" and iss.startswith("https://")):
        raise BadToken(f"The sign-in token isn't from {LABELS.get(provider, provider)}.")
    if alg == "HS256":
        raise BadToken(f"This {LABELS.get(provider, provider)} project signs with a shared secret. Switch it to signing "
                       "keys (for Supabase: Project settings › JWT keys) so Kohda can check sign-ins.")
    if alg not in ("RS256", "ES256"):
        raise BadToken("The sign-in token uses a signature Kohda doesn't check (RS256 or ES256 only).")
    now = time.time()
    exp, nbf = claims.get("exp"), claims.get("nbf")
    if not isinstance(exp, int | float) or exp < now - LEEWAY:
        raise BadToken("The sign-in token has expired.")
    if isinstance(nbf, int | float) and nbf > now + LEEWAY:
        raise BadToken("The sign-in token isn't valid yet.")
    if provider == "firebase" and claims.get("aud") != iss.removeprefix(FIREBASE_ISS):
        raise BadToken("The sign-in token is for another Firebase project.")
    azp = claims.get("azp")  # Clerk: the site that asked for the token
    if (provider == "clerk" and isinstance(azp, str) and azp.startswith("http") and origins
            and azp.rstrip("/").lower() not in {o.rstrip("/").lower() for o in origins}):
        raise BadToken("The sign-in token was made for another site.")
    url = keys_url(iss, provider)
    data = f"{head}.{body}".encode()
    for attempt in (1, 2):  # a key the service just rotated in: read its keys once more
        keys = await _fetch_keys(url, fresh=attempt == 2)
        key = next((k for k in keys if k.get("kid") == header.get("kid")), None) or (keys[0] if len(keys) == 1 else None)
        if key:
            break
    if not key:
        raise BadToken("The sign-in service has no key for this token.")
    ok = rsa_ok(key, data, sig) if alg == "RS256" and key.get("kty") == "RSA" else (
        ec_ok(key, data, sig) if alg == "ES256" and key.get("kty") == "EC" else False)
    if not ok:
        raise BadToken("The sign-in token's signature doesn't match.")
    sub = str(claims.get("sub") or "").strip()
    if not sub or len(sub) > 200:
        raise BadToken("The sign-in token has no user id (sub).")
    name = claims.get("name") or " ".join(str(claims.get(k) or "") for k in ("given_name", "family_name")).strip()
    email = str(claims.get("email") or "")[:320].strip()
    user = AppUser(external_id=sub, name=str(name or "")[:200].strip(), email=email, role=_role(claims),
                   email_verified=bool(email) and claims.get("email_verified") is not False)
    return user, iss
