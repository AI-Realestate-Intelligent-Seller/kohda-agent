"""The chat panel's hosted sign-in check: Clerk, Auth0, Supabase and Firebase tokens, checked with their public keys."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time

import pytest

from kohda.panel import hosted
from kohda.panel.tokens import BadToken

# A throwaway RSA key made for these tests only (openssl genrsa 2048).
RSA_N = int(
    "b472ba8345565bc67f6202c85ce57c29865f1c6341544d860a8b6ac7b8840a00e24968e16b3dd628d38f32b468dd699a4f0e"
    "3ee7705a560bc400f6ff089b46dcb740ad3f7b5c0fe44af3852b8d926089adc70d461b1485a0573260fe509274410955247f"
    "47c295bad65111b2fee051950ee6f550139c810387c8bed19d4b3c69341ece86527a5179eafba18255c9d86307dba47e296d"
    "4d7f8b959389295995f82b67208870ec7e538e9fe1cf1e65efa5d7bf90fdcb2048f6722ea8dfb5b9f44a1da2363b2f3a8ecb"
    "66c7791404169fc7ad581ff98a8ce7ffc0ac93daaefbe15d2bcd999be543db630218aff97f13e59fcc45b5d5dee26030213a"
    "c10f96ef6aa7", 16)
RSA_D = int(
    "12580b6fe6da4045833e4276d342c7b182507996a42b341fa9436d07d551244c875f3118a15f4d9324414d6ff10279317a51"
    "ecc1230c7becd6f070d63d03695bc20c02d0b8f3589b90fc5a905d39abde08857b6af76674587824cdf417301c3e09a5d72a"
    "529ae1bfcc4e677f367be0049d8435c75331b8c7d418eb3fc1e971159110de777a3532f8cd3805a3bd9321fc37c32a2f4aae"
    "6ce02398d783255f76582349955cc8a5514ee71f4edd0b09ea9205e3cc276911b4a728a48b2a1a5b6bf95e1607bd3f8c7950"
    "15acf556995b12031d2b4d661d1bfde75870e7821b66b2a2e488866bcd4a40d9a7899ef65049bb3626945b9eb3adc15734f3"
    "6dbfe0a92091", 16)
EC_D = 0xC9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def num(i: int, size: int | None = None) -> str:
    return b64(i.to_bytes(size or (i.bit_length() + 7) // 8, "big"))


RSA_JWK = {"kty": "RSA", "kid": "r1", "n": num(RSA_N), "e": num(65537)}
_Q = hosted.ec_mul(EC_D, hosted._G)
EC_JWK = {"kty": "EC", "kid": "e1", "crv": "P-256", "x": num(_Q[0], 32), "y": num(_Q[1], 32)}


def rs256(claims: dict, kid: str = "r1") -> str:
    head = b64(json.dumps({"alg": "RS256", "kid": kid}).encode())
    body = b64(json.dumps(claims).encode())
    t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(f"{head}.{body}".encode()).digest()
    k = (RSA_N.bit_length() + 7) // 8
    em = int.from_bytes(b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t, "big")
    return f"{head}.{body}.{b64(pow(em, RSA_D, RSA_N).to_bytes(k, 'big'))}"


def es256(claims: dict, kid: str = "e1") -> str:
    head = b64(json.dumps({"alg": "ES256", "kid": kid}).encode())
    body = b64(json.dumps(claims).encode())
    e = int.from_bytes(hashlib.sha256(f"{head}.{body}".encode()).digest(), "big")
    while True:
        k = secrets.randbelow(hosted._N - 1) + 1
        r = hosted.ec_mul(k, hosted._G)[0] % hosted._N
        s = pow(k, -1, hosted._N) * (e + r * EC_D) % hosted._N
        if r and s:
            break
    return f"{head}.{body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


CLERK = "https://happy-cat-12.clerk.accounts.dev"


def claims(**kw) -> dict:
    now = int(time.time())
    return {"iss": CLERK, "sub": "user_1", "iat": now, "exp": now + 60, "azp": "https://shop.example.com", **kw}


@pytest.fixture
def keys(monkeypatch):
    asked: list[str] = []

    async def fetch(url, *, fresh=False):
        asked.append(url)
        return [RSA_JWK, EC_JWK]

    monkeypatch.setattr(hosted, "_fetch_keys", fetch)
    return asked


async def test_clerk_tokens_rs256_and_es256(keys):
    origins = ["https://shop.example.com"]
    who, iss = await hosted.verify(rs256(claims(org_role="org:admin")), "clerk", "", origins)
    assert (who.external_id, who.role, iss) == ("user_1", "admin", CLERK)
    assert keys == [CLERK + "/.well-known/jwks.json"]
    who, _ = await hosted.verify(es256(claims(public_metadata={"role": "Agent"})), "clerk", CLERK, origins)
    assert who.role == "agent"


@pytest.mark.parametrize(("token", "pinned", "why"), [
    (lambda: rs256(claims(exp=int(time.time()) - 600)), "", "expired"),
    (lambda: rs256(claims(azp="https://evil.example")), "", "another site"),
    (lambda: rs256(claims(iss="https://other-dog-9.clerk.accounts.dev")), CLERK, "another sign-in service"),
    (lambda: rs256(claims(iss="https://evil.example")), "", "isn't from Clerk"),
    (lambda: rs256(claims()).rsplit(".", 1)[0] + "." + b64(b"x" * 256), "", "signature"),
    (lambda: es256(claims())[:-4] + "AAAA", "", "signature"),
    (lambda: rs256(claims(sub="")), "", "user id"),
])
async def test_bad_tokens_are_refused(keys, token, pinned, why):
    with pytest.raises(BadToken, match=why):
        await hosted.verify(token(), "clerk", pinned, ["https://shop.example.com"])


async def test_firebase_supabase_and_shared_secrets(keys):
    fb = "https://securetoken.google.com/shop-123"
    who, _ = await hosted.verify(rs256(claims(iss=fb, aud="shop-123", email="ann@shop.test", azp=None)), "firebase", "", [])
    assert who.email == "ann@shop.test" and keys[-1] == hosted.FIREBASE_KEYS
    with pytest.raises(BadToken, match="another Firebase project"):
        await hosted.verify(rs256(claims(iss=fb, aud="other")), "firebase", "", [])
    sb = "https://abcd.supabase.co/auth/v1"
    who, _ = await hosted.verify(es256(claims(iss=sb, role="authenticated", app_metadata={"role": "broker"})), "supabase", "", [])
    assert who.role == "broker"
    hs = b64(json.dumps({"alg": "HS256"}).encode()) + "." + b64(json.dumps(claims(iss=sb)).encode()) + ".eA"
    with pytest.raises(BadToken, match="shared secret"):
        await hosted.verify(hs, "supabase", "", [])


def test_providers():
    assert hosted.provider_of(CLERK) == "clerk" and hosted.provider_of("https://clerk.shop.com") == "clerk"
    assert hosted.provider_of("https://shop.us.auth0.com/") == "auth0"
    assert hosted.provider_of("https://abcd.supabase.co/auth/v1") == "supabase"
    assert hosted.provider_of("https://securetoken.google.com/p") == "firebase"
    assert hosted.provider_of("http://happy.clerk.accounts.dev") is None and hosted.provider_of("https://x.com") is None
