"""The HTTP API: header sign-in, admin routes, settings, keys, streaming and the language header."""

from __future__ import annotations

import json

from fakes import Script, Typist, ai, b64, rules
from fastapi.testclient import TestClient

from kohda.main import create_app


def test_http_auth_and_admin(monkeypatch):
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    app = create_app(model_factory=lambda: Script(replies=[], seen=[]))
    user = {"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent"}
    with TestClient(app) as http:
        assert http.get("/health").json() == {"ok": True, "commit": None}
        monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123")  # on Render: the deployed commit (the Coding desk waits for it)
        assert http.get("/health").json() == {"ok": True, "commit": "abc123"}
        assert http.get("/status").status_code == 401
        assert http.get("/status", headers={"X-Kohda-Key": "wrong", "X-Kohda-User": b64(user)}).status_code == 401
        ok = http.get("/status", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": b64(user)})
        assert ok.status_code == 200 and ok.json()["name"] == "Kohda" and ok.json()["usedToday"] == 0
        assert http.get("/admin/actions", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": b64(user)}).status_code == 403
        admin = {**user, "role": "admin"}
        assert http.get("/admin/usage?days=7", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": b64(admin)}).json()["days"] == 7
        missing = http.get("/threads/nope", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": b64(user)})
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_stream_over_http(hub_calls, monkeypatch):
    from kohda.core import config

    s = config.settings()
    monkeypatch.setattr(s, "database_url", "")
    with TestClient(create_app(lambda: Typist(replies=[ai(text="Hello there, Sam.")], seen=[]))) as client:
        headers = {"X-Kohda-Key": s.service_key, "Accept": "text/event-stream",
                   "X-Kohda-User": b64({"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent"})}
        res = client.post("/ask", json={"text": "hi"}, headers=headers)
        assert res.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(e[6:]) for e in res.text.split("\n\n") if e.startswith("data: ")]
        assert events[-1]["type"] == "done" and events[-1]["thread"]["messages"][-1]["text"] == "Hello there, Sam."
        monkeypatch.setattr(s, "daily_limit", 1)  # refused before it starts: a normal error
        assert client.post("/ask", json={"text": "again"}, headers=headers).status_code == 429


def test_settings_over_http():
    with TestClient(create_app(model_factory=lambda: Script(replies=[], seen=[]))) as http:
        def headers(role):
            return {"X-Kohda-Key": "svc-test", "X-Kohda-User": b64({"id": "u1", "name": "Olive", "email": "o@spacematch.test", "role": role})}

        assert http.get("/admin/settings", headers=headers("agent")).status_code == 403
        assert http.put("/admin/settings", json=rules(), headers=headers("ops")).status_code == 403
        before = http.get("/admin/settings", headers=headers("admin")).json()
        assert before["updatedBy"] is None and before["webSearch"] is True
        saved = http.put("/admin/settings", json=rules(limitsOn=True, messagesPerDay=5), headers=headers("admin")).json()
        assert saved["messagesPerDay"] == 5 and saved["updatedBy"] == "Olive"
        assert http.get("/status", headers=headers("agent")).json()["dailyLimit"] == 5
        for bad in ({"messagesPerDay": 0}, {"searchesPerQuestion": 50}, {"limitsOn": "yes"}, {"surprise": 1},
                    {"sitesMode": "only"}, {"sites": ["https://zillow.com"]}, {"sites": ["*.zillow.com"]},
                    {"sitesMode": "block", "sites": ["a.com", "a.com"]}, {"fetchesPerQuestion": 0}):
            assert http.put("/admin/settings", json=rules(**bad), headers=headers("admin")).status_code == 422


def test_key_status_over_http():
    with TestClient(create_app(model_factory=lambda: Script(replies=[], seen=[]))) as http:
        def headers(role):
            return {"X-Kohda-Key": "svc-test", "X-Kohda-User": b64({"id": "u1", "name": "Olive", "email": "o@spacematch.test", "role": role})}

        assert http.get("/admin/keys", headers=headers("agent")).status_code == 403
        res = http.get("/admin/keys?days=16", headers=headers("admin"))
        assert res.status_code == 200
        body = res.json()
        assert body["anthropic"] == {**body["anthropic"], "set": True, "last4": "-key"}  # KOHDA_ANTHROPIC_API_KEY=test-not-a-key
        assert "test-not-a-key" not in res.text  # never the whole key
        assert body["voyage"]["tokens"] == 0 and body["voyage"]["costUsd"] == 0
        assert {"model", "costUsd"} <= set(body["anthropic"]) and {"set", "last4", "model", "enabled"} <= set(body["voyage"])


def test_language_rule_and_header_parsing():
    from kohda.agent_folder.skills import clean_languages, language_rule

    assert clean_languages(["UR", "ur", "xx", 5]) == ("ur",)
    assert clean_languages(None) == ("en",) and clean_languages("es") == ("en",) and clean_languages([]) == ("en",)
    assert language_rule(("en",)) == ""
    only_urdu = language_rule(("ur",))
    assert "Urdu (main)" in only_urdu and "still answer in Urdu" in only_urdu and "Urdu letters" in only_urdu

    app = create_app(model_factory=lambda: Script(replies=[], seen=[]))
    user = {"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent", "languages": ["es", "bogus"]}
    with TestClient(app) as http:  # an odd languages value never blocks the person
        assert http.get("/status", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": b64(user)}).status_code == 200
        assert http.get("/status", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": b64({**user, "languages": "nope"})}).status_code == 200
