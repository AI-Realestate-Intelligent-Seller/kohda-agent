"""The web app and the API from one address (cloud/web.py)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kohda.cloud.web import PAGE, WebApp

ROUTER = Path(__file__).parents[2] / "web/src/app/router.tsx"


@pytest.fixture
def client(tmp_path, monkeypatch):
    from kohda.agent_folder import skills
    from kohda.core import config
    from kohda.main import create_app
    from kohda.storage import uploads

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "assets/app-1.js").write_text("app()")
    (tmp_path / "kohda-panel.js").write_text("panel()")
    s = config.settings()
    for key, value in {"mode": "cloud", "session_secret": "x" * 40, "database_url": "", "web_url": "http://testserver",
                       "public_url": "http://testserver/api", "web_dir": str(tmp_path), "slack_signing_secret": "s" * 32}.items():
        monkeypatch.setattr(s, key, value)
    skills.load_all.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    skills.load_all.cache_clear()  # as the cloud fixture in tests/projects: the next tests are the Hub's again
    uploads.use(uploads.HubUploads())


def test_pages_files_and_the_api(client):
    for page in ("/", "/sign-in", "/w/wsp_1/chat/t1", "/panel/pnl_1", "/visit/vis_1", "/panel/connected", "/join/tok"):
        got = client.get(page)
        assert got.status_code == 200 and "root" in got.text and got.headers["cache-control"] == "no-cache", page
        assert "x-frame-options" not in got.headers  # the chat panel is a frame on the app's page
    assert "immutable" in client.get("/assets/app-1.js").headers["cache-control"]
    panel = client.get("/kohda-panel.js")
    assert panel.text == "panel()" and "javascript" in panel.headers["content-type"] and panel.headers["cache-control"] == "no-cache"
    assert client.head("/kohda-panel.js").status_code == 200
    # the API: under /api for browsers, and without it for Slack, callbacks and health checks
    assert client.get("/health").json() == client.get("/api/health").json()
    assert client.get("/api/auth/me").json()["error"]["code"] == client.get("/auth/me").json()["error"]["code"] == "unauthorized"
    for path in ("/slack/events", "/api/slack/events"):
        assert client.post(path, content=b"{}").json()["error"]["code"] == "bad_signature"
    assert "light" in client.get("/api/panel/pnl_none/theme").json()  # not the page /panel/…
    assert client.get("/assets/none.js").status_code == 404 and client.get("/assets/%2e%2e/%2e%2e/etc/passwd").status_code == 404


def test_every_page_of_the_web_app_is_known():
    paths = re.findall(r'path: "([^"]+)"', ROUTER.read_text())
    tops = [p for p in paths if p.startswith("/") or p in ("welcome", "connect-app") or p.startswith("w/")]
    assert len(tops) >= 9
    for p in tops:
        assert PAGE.match("/" + re.sub(r":\w+", "x1", p.lstrip("/"))), p


def test_a_missing_build_stops_the_start(tmp_path):
    with pytest.raises(RuntimeError, match="index.html"):
        WebApp(lambda *a: None, str(tmp_path))
