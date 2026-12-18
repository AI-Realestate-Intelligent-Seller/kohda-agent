"""The API reference at /docs: off by default, and when on, only the app's admins get in."""

from __future__ import annotations

import os

os.environ["KOHDA_ANTHROPIC_API_KEY"] = "test-not-a-key"
os.environ["KOHDA_SERVICE_KEY"] = "svc-test"
os.environ["KOHDA_DATABASE_URL"] = ""

import httpx
import pytest
from fastapi.testclient import TestClient

from kohda.api import docs
from kohda.core.config import settings
from kohda.hub import client as hub_api
from kohda.main import create_app

PEOPLE = {"boss@spacematch.test": ("right-pass", "admin"), "sam@spacematch.test": ("right-pass", "agent")}


@pytest.fixture
def hub(monkeypatch):
    """A fake app sign-in: password check, session read, sign-out."""
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/sign-in/email"):
            import json
            body = json.loads(request.content)
            person = PEOPLE.get(body["email"])
            if not person or person[0] != body["password"]:
                return httpx.Response(401, json={"message": "Invalid email or password"})
            return httpx.Response(200, json={"token": "t"}, headers={"set-cookie": f"sm.session={body['email']}; Path=/; HttpOnly; Domain=.spacematch.test"})
        if request.url.path.endswith("/get-session"):
            email = request.headers.get("cookie", "").removeprefix("sm.session=")
            return httpx.Response(200, json={"user": {"id": "u-" + email, "email": email, "role": PEOPLE[email][1]}})
        return httpx.Response(200, json={"success": True})

    fake = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(hub_api, "client", lambda: fake)
    return seen


@pytest.fixture
def docs_on(monkeypatch):
    monkeypatch.setenv("KOHDA_DOCS", "true")
    settings.cache_clear()
    yield
    settings.cache_clear()


def test_docs_off_unless_turned_on(monkeypatch):
    monkeypatch.setenv("KOHDA_DOCS", "false")  # beats a local .env
    settings.cache_clear()
    try:
        c = TestClient(create_app())
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404
    finally:
        settings.cache_clear()


def test_docs_need_an_admin_sign_in(docs_on, hub):
    c = TestClient(create_app())
    r = c.get("/docs", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/docs/login"
    assert c.get("/openapi.json").status_code == 401

    r = c.post("/docs/login", data={"email": "boss@spacematch.test", "password": "wrong"}, follow_redirects=False)
    assert r.status_code == 401 and "Wrong email or password" in r.text
    r = c.post("/docs/login", data={"email": "sam@spacematch.test", "password": "right-pass"}, follow_redirects=False)
    assert r.status_code == 401 and "admins only" in r.text
    assert c.get("/openapi.json").status_code == 401

    r = c.post("/docs/login", data={"email": "boss@spacematch.test", "password": "right-pass"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/docs"
    assert hub[-1].endswith("/sign-out")  # the checking session is ended at once
    assert "swagger-ui" in c.get("/docs").text
    schema = c.get("/openapi.json").json()

    # Grouped by module, in the order docs.TAGS gives, and every route has a group.
    assert [t["name"] for t in schema["tags"]] == [t["name"] for t in docs.TAGS]
    used = {t for path in schema["paths"].values() for op in path.values() for t in op.get("tags", [])}
    assert used == {t["name"] for t in docs.TAGS}
    assert all(op.get("tags") for path in schema["paths"].values() for op in path.values())
    assert "/docs/login" not in schema["paths"]
    assert {"X-Kohda-Key", "X-Kohda-User"} <= set(schema["components"]["securitySchemes"])

    c.post("/docs/logout")
    assert c.get("/openapi.json").status_code == 401


def test_forged_or_expired_cookie_is_refused(docs_on):
    good = docs.make_token({"id": "u1", "email": "boss@spacematch.test", "role": "admin"})
    assert docs.read_token(good)["email"] == "boss@spacematch.test"
    payload, sig = good.rsplit(".", 1)
    assert docs.read_token(payload + "." + sig[:-2] + "AA") is None
    assert docs.read_token(docs.make_token({"id": "u1", "email": "a@b", "role": "admin"}, now=0)) is None
    assert docs.read_token(docs.make_token({"id": "u1", "email": "a@b", "role": "agent"})) is None
