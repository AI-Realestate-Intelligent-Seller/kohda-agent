"""Standalone Kohda (KOHDA_MODE=cloud): sign-in, sessions, workspaces, and chat routes scoped to a workspace member."""

from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fakes import Script, ai, call
from fastapi.testclient import TestClient

from kohda.agent_folder import skills
from kohda.cloud import oauth, tokens
from kohda.cloud.models import Profile


@pytest.fixture
def cloud(monkeypatch):
    """A cloud-mode app (accounts in memory) and a sign-in helper. Google/GitHub are never called."""
    from kohda.core import config
    from kohda.main import create_app

    s = config.settings()
    for key, value in {"mode": "cloud", "session_secret": "test-secret", "database_url": "", "web_url": "http://web.test",
                       "public_url": "http://testserver", "google_client_id": "g-id", "google_client_secret": "g-secret",
                       "github_client_id": "h-id", "github_client_secret": "h-secret", "daily_limit": 0}.items():
        monkeypatch.setattr(s, key, value)
    skills.load_all.cache_clear()
    people: dict[str, Profile] = {}

    async def profile_from_code(provider, code):
        return people[code]

    monkeypatch.setattr(oauth, "profile_from_code", profile_from_code)
    model = Script(replies=[], seen=[])

    def sign_in(client, profile: Profile, provider: str = "google") -> None:
        people[profile.subject] = profile
        start = client.get(f"/auth/{provider}/start", params={"next": "/w"}, follow_redirects=False)
        assert start.status_code == 302 and start.headers["location"].startswith(oauth.PROVIDERS[provider].authorize_url)
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        back = client.get(f"/auth/{provider}/callback", params={"code": profile.subject, "state": state}, follow_redirects=False)
        assert back.status_code == 302 and back.headers["location"] == "http://web.test/w"

    with TestClient(create_app(lambda: model)) as client:
        yield client, sign_in, model
    skills.load_all.cache_clear()
    from kohda.storage import uploads

    uploads.use(uploads.HubUploads())  # cloud mode put its own file store in place


ANN = Profile(provider="google", subject="g-ann", email="ann@example.test", name="Ann Lee")
BEN = Profile(provider="google", subject="g-ben", email="ben@example.test", name="Ben Ray")


def test_state_and_next_are_safe(monkeypatch):
    from kohda.core import config

    monkeypatch.setattr(config.settings(), "session_secret", "test-secret")
    state = tokens.sign_state({"p": "google", "n": "abc"})
    assert tokens.read_state(state)["n"] == "abc"
    assert tokens.read_state(state[:-2] + "xx") is None  # changed
    assert tokens.read_state("nonsense") is None
    monkeypatch.setattr(time, "time", lambda: 10**10)
    assert tokens.read_state(state) is None  # too old
    assert tokens.safe_next("/projects?x=1") == "/projects?x=1"
    for bad in ("https://evil.test", "//evil.test", "/\\evil.test", "", None):
        assert tokens.safe_next(bad) == "/"


def test_sign_in_session_and_sign_out(cloud):
    client, sign_in, _ = cloud
    assert client.get("/auth/providers").json() == {"google": True, "github": True, "email": False}
    assert client.get("/auth/me").status_code == 401
    sign_in(client, ANN)
    me = client.get("/auth/me").json()
    assert me["user"]["email"] == "ann@example.test" and me["workspaces"] == []
    # The same verified email through GitHub is the same person.
    sign_in(client, Profile(provider="github", subject="h-ann", email="ANN@example.test", name="Ann L."), provider="github")
    assert client.get("/auth/me").json()["user"]["id"] == me["user"]["id"]
    assert client.post("/auth/sign-out").status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_callback_refuses_a_forged_or_cancelled_sign_in(cloud):
    client, _, _ = cloud
    forged = client.get("/auth/google/callback", params={"code": "g-ann", "state": "forged"}, follow_redirects=False)
    assert forged.headers["location"].startswith("http://web.test/sign-in?error=")
    cancelled = client.get("/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert "cancelled" in parse_qs(urlparse(cancelled.headers["location"]).query)["error"][0]
    assert client.get("/auth/nope/start", follow_redirects=False).status_code == 404


def test_workspaces_belong_to_their_members(cloud):
    client, sign_in, _ = cloud
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "  Todo   app "}).json()
    assert ws["name"] == "Todo app" and ws["role"] == "owner"
    assert client.post("/workspaces", json={"name": ""}).status_code == 422
    assert client.patch(f"/workspaces/{ws['id']}", json={"name": "Todo"}).json()["name"] == "Todo"
    assert [m["email"] for m in client.get(f"/workspaces/{ws['id']}/members").json()] == ["ann@example.test"]
    client.post("/auth/sign-out")
    sign_in(client, BEN)
    assert client.get("/workspaces").json() == []
    assert client.get(f"/workspaces/{ws['id']}").status_code == 404


def test_chat_runs_as_the_workspace_member(cloud):
    client, sign_in, model = cloud
    sign_in(client, ANN)
    one = client.post("/workspaces", json={"name": "One"}).json()["id"]
    two = client.post("/workspaces", json={"name": "Two"}).json()["id"]
    assert client.get("/status").status_code == 400  # which workspace?
    assert client.get("/status", headers={"X-Kohda-Workspace": "wsp_other"}).status_code == 404
    model.replies.append(ai(text="Hello Ann."))
    answer = client.post("/ask", json={"text": "hi"}, headers={"X-Kohda-Workspace": one})
    assert answer.status_code == 200 and answer.json()["messages"][-1]["text"] == "Hello Ann."
    assert len(client.get("/threads", headers={"X-Kohda-Workspace": one}).json()) == 1
    assert client.get("/threads", headers={"X-Kohda-Workspace": two}).json() == []  # chats stay in their workspace
    # The general assistant: no app API, so no skill tools and no skills catalog.
    sent = model.seen[-1]
    assert "Skills you can load" not in sent[0].content and "You are Kohda" in sent[0].content
    # Hub-wide admin pages aren't there in cloud mode.
    assert client.get("/admin/actions", headers={"X-Kohda-Workspace": one}).status_code == 404


@pytest.fixture
def local(cloud, monkeypatch):
    """Email sign-up as on localhost with mail off: codes stay in mail.outbox."""
    from kohda.cloud import mail
    from kohda.cloud.routes import email_sign_in

    monkeypatch.setattr(email_sign_in, "on_localhost", lambda: True)
    mail.outbox.clear()
    return cloud


ZOE = {"firstName": " Zoe ", "lastName": "Khan", "email": "Zoe@Example.test", "password": "correct horse 1", "acceptTerms": True}


def _code() -> str:
    from kohda.cloud import mail

    return re.search(r": (\d{6})", mail.outbox[-1].text).group(1)


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def test_sign_up_with_email_then_the_welcome_questions(local, caplog):
    from kohda.cloud import mail

    caplog.set_level("DEBUG")
    caplog.set_level("DEBUG", logger="kohda.trace")  # also where KOHDA_ENV is production, as in CI

    client, _, model = local
    assert client.post("/auth/sign-up", json={**ZOE, "acceptTerms": False}).json()["error"]["code"] == "terms"
    assert client.post("/auth/sign-up", json={**ZOE, "password": "12345678"}).json()["error"]["code"] == "weak_password"
    started = client.post("/auth/sign-up", json=ZOE).json()["id"]
    code = _code()
    assert mail.outbox[-1].to == "zoe@example.test" and code not in mail.outbox[-1].subject
    assert client.post("/auth/sign-in", json={"email": ZOE["email"], "password": ZOE["password"]}).status_code == 401  # not yet
    assert client.post("/auth/verify", json={"id": started, "code": _wrong(code)}).json()["error"]["code"] == "wrong_code"
    assert client.post("/auth/verify", json={"id": started, "code": code}).status_code == 204
    assert client.post("/auth/verify", json={"id": started, "code": code}).json()["error"]["code"] == "code_expired"  # once
    trace = "\n".join(r.getMessage() for r in caplog.records if r.name == "kohda.trace")
    assert "sign_up()" in trace and ZOE["password"] not in trace and "scrypt$" not in trace and code not in trace
    me = client.get("/auth/me").json()
    assert me["user"]["name"] == "Zoe Khan" and me["user"]["termsAccepted"] and not me["user"]["onboarded"]

    about = {"role": "Founder", "coding": "none", "industry": "Real estate", "goals": ["Build or change an app"], "tools": ["Gmail"]}
    assert client.post("/onboarding", json={"about": about}).json()["error"]["code"] == "workspace_name"
    made = client.post("/onboarding", json={"about": about, "workspaceName": " Zoe  Homes ", "teamSize": "2-5"}).json()["workspaceId"]
    assert client.post("/onboarding", json={"workspaceName": "Again"}).json()["workspaceId"] == made  # sent twice: one workspace
    me = client.get("/auth/me").json()
    assert me["user"]["onboarded"] and me["user"]["about"]["industry"] == "Real estate"
    assert [(w["name"], w["teamSize"]) for w in me["workspaces"]] == [("Zoe Homes", "2-5")]
    # Kohda has the answers in chat.
    model.replies.append(ai(text="Hi Zoe."))
    client.post("/ask", json={"text": "hi"}, headers={"X-Kohda-Workspace": made})
    assert "industry: Real estate" in str(model.seen[-1]) and "doesn't code" in str(model.seen[-1])


def test_passwords_codes_and_guessing(local):
    client, sign_in, _ = local
    from kohda.cloud import mail

    sign_in(client, Profile(provider="google", subject="g-zoe", email="zoe@example.test", name="Zoe G"))
    first = client.get("/auth/me").json()["user"]["id"]
    assert not client.get("/auth/me").json()["user"]["termsAccepted"]
    assert client.post("/onboarding", json={"workspaceName": "W"}).json()["error"]["code"] == "terms"
    client.post("/auth/sign-out")
    # The same address with a password is the same person, once the code proves it.
    started = client.post("/auth/sign-up", json=ZOE).json()["id"]
    code = _code()
    for _ in range(5):
        client.post("/auth/verify", json={"id": started, "code": _wrong(code)})
    assert client.post("/auth/verify", json={"id": started, "code": code}).status_code == 400  # five tries, then it's dead
    started = client.post("/auth/sign-up", json=ZOE).json()["id"]
    assert client.post("/auth/verify", json={"id": started, "code": _code()}).status_code == 204
    assert client.get("/auth/me").json()["user"]["id"] == first
    old = client.cookies["kohda_session"]

    count = len(mail.outbox)
    assert client.post("/auth/forgot", json={"email": "nobody@example.test"}).json()["id"]  # says nothing
    assert len(mail.outbox) == count
    asked = client.post("/auth/forgot", json={"email": "zoe@example.test"}).json()["id"]
    code = _code()
    assert client.post("/auth/verify", json={"id": asked, "code": code}).status_code == 400  # a reset code isn't a sign-up
    assert client.post("/auth/reset", json={"id": asked, "code": code, "password": "brand new pass 2"}).status_code == 204
    client.cookies.clear()
    client.cookies.set("kohda_session", old)
    assert client.get("/auth/me").status_code == 401  # the old session ended
    client.cookies.clear()
    assert client.post("/auth/sign-in", json={"email": "ZOE@example.test ", "password": "brand new pass 2"}).status_code == 204
    for _ in range(10):
        assert client.post("/auth/sign-in", json={"email": "zoe@example.test", "password": "nope"}).status_code == 401
    assert client.post("/auth/sign-in", json={"email": "zoe@example.test", "password": "brand new pass 2"}).status_code == 429


def test_email_sign_up_is_off_without_mail_on_a_deployed_kohda(cloud):
    client, _, _ = cloud
    assert client.post("/auth/sign-up", json=ZOE).json()["error"]["code"] == "mail_off"


def test_files_belong_to_their_owner_and_feed_the_chat(cloud):
    from kohda.storage.uploads import uploads

    client, sign_in, model = cloud
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    assert client.post("/uploads", headers=h, files={"file": ("x.exe", b"MZ", "application/x-msdownload")}).status_code == 415
    up = client.post("/uploads", headers=h, files={"file": ("notes.md", b"# Plan\nShip it", "text/markdown")}).json()
    assert up["id"].startswith("up:") and up["mimeType"] == "text/markdown" and up["source"] == "upload"
    got = client.get(f"/uploads/{up['id']}/content", params={"workspace": ws})
    assert got.content == b"# Plan\nShip it" and got.headers["content-disposition"].startswith("inline")
    assert "sandbox" in got.headers["content-security-policy"]
    # A PDF opens in the browser's viewer (no sandbox), framed only by Kohda's web app; downloaded, it's sandboxed.
    pdf = client.post("/uploads", headers=h, files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}).json()["id"]
    policy = client.get(f"/uploads/{pdf}/content", params={"workspace": ws}).headers["content-security-policy"]
    assert "sandbox" not in policy and "frame-ancestors 'self' http://web.test" in policy
    down = client.get(f"/uploads/{pdf}/content", params={"workspace": ws, "download": "1"})
    assert down.headers["content-type"] == "application/octet-stream" and "sandbox" in down.headers["content-security-policy"]
    # The attached document's text reaches Claude.
    model.replies.append(ai(text="It says ship it."))
    client.post("/ask", headers=h, json={"text": "what does it say?", "attachments": [{"id": up["id"], "name": "notes.md", "mimeType": "text/markdown"}]})
    assert "Ship it" in str(model.seen[-1][-1].content)
    # Files Kohda makes are kept as the person's, marked as Kohda's.
    import asyncio

    from kohda.core.caller import Caller

    me = client.get("/auth/me").json()["user"]["id"]
    made = asyncio.run(uploads().save(Caller(id=f"{ws}:{me}", name="Ann", email="ann@example.test", role="owner"), "chart.png", "image/png", b"PNG"))
    assert [f["id"] for f in client.get("/uploads", headers=h, params={"source": "kohda"}).json()] == [made["id"]]
    # Nobody else can read them.
    client.post("/auth/sign-out")
    sign_in(client, BEN)
    other = client.post("/workspaces", json={"name": "Ben's"}).json()["id"]
    assert client.get(f"/uploads/{up['id']}/content", params={"workspace": other}).status_code == 404
    assert client.get(f"/uploads/{up['id']}/content", params={"workspace": ws}).status_code == 404  # not his workspace


def test_voice_writes_out_with_gemini_and_speaks_with_elevenlabs(cloud, monkeypatch):
    """Gemini and ElevenLabs are faked: what Kohda sends them, what comes back, and the limits around them."""
    import json as jsonlib

    import httpx

    from kohda.cloud import voice
    from kohda.core import config

    client, sign_in, _ = cloud
    s = config.settings()
    monkeypatch.setattr(s, "gemini_api_key", "")
    monkeypatch.setattr(s, "elevenlabs_api_key", "")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    wav = ("talk.wav", b"RIFF" + b"\0" * 4000, "audio/wav")

    # Not set up: the web app is told, and the routes say so plainly.
    assert client.get("/voice", headers=h).json() == {"transcribe": False, "speak": False}
    assert client.post("/voice/transcribe", headers=h, files={"audio": wav}).status_code == 501
    assert client.post("/voice/speak", headers=h, json={"text": "hi"}).status_code == 501

    monkeypatch.setattr(s, "gemini_api_key", "gem-key")
    monkeypatch.setattr(s, "elevenlabs_api_key", "eleven-key")
    monkeypatch.setattr(s, "gemini_transcribe_models", "retired-model,good-model")
    seen: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "retired-model" in request.url.path:
            return httpx.Response(404, json={"error": {"message": "gone"}})
        if request.url.host == "generativelanguage.googleapis.com":
            answer = jsonlib.dumps({"text": "Book a showing for Friday"})
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": answer}]}}]})
        return httpx.Response(200, content=b"ID3mp3", headers={"content-type": "audio/mpeg"})

    voice.use_http(httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    voice.reset_limits()
    try:
        assert client.get("/voice", headers=h).json() == {"transcribe": True, "speak": True}
        got = client.post("/voice/transcribe", headers=h, files={"audio": wav})
        assert got.json() == {"text": "Book a showing for Friday"}
        gemini = seen[-1]  # the retired model was skipped
        assert "good-model" in gemini.url.path and gemini.headers["x-goog-api-key"] == "gem-key"
        sent = jsonlib.loads(gemini.content)["contents"][0]["parts"][0]["inline_data"]
        assert sent["mime_type"] == "audio/wav" and sent["data"]
        assert "Write this recording out." in gemini.content.decode()  # no language chosen: Gemini tells by itself
        client.post("/voice/transcribe", headers=h, files={"audio": wav}, data={"language": "ur"})
        assert "speaking Urdu" in jsonlib.loads(seen[-1].content)["contents"][0]["parts"][1]["text"]
        # Unsupported formats and tiny clicks never reach Gemini.
        assert client.post("/voice/transcribe", headers=h, files={"audio": ("a.exe", b"MZ" * 900, "application/x-msdownload")}).status_code == 415
        calls = len(seen)
        assert client.post("/voice/transcribe", headers=h, files={"audio": ("c.wav", b"RIFF", "audio/wav")}).json() == {"text": ""}
        assert len(seen) == calls

        spoken = client.post("/voice/speak", headers=h, json={"text": "  Your  showing\nis booked. "})
        assert spoken.status_code == 200 and spoken.content == b"ID3mp3" and spoken.headers["content-type"] == "audio/mpeg"
        eleven = seen[-1]
        assert eleven.url.host == "api.elevenlabs.io" and eleven.headers["xi-api-key"] == "eleven-key"
        assert jsonlib.loads(eleven.content) == {"text": "Your showing is booked.", "model_id": s.elevenlabs_tts_model}
        assert eleven.url.path.endswith(f"/{s.elevenlabs_voice_id}")
        # Urdu (and other scripts the fast model lacks) is read by the wide model.
        client.post("/voice/speak", headers=h, json={"text": "آپ کی شوئنگ بک ہو گئی ہے"})
        assert jsonlib.loads(seen[-1].content)["model_id"] == s.elevenlabs_wide_tts_model

        # The hourly limit per person.
        monkeypatch.setattr(s, "voice_hourly_limit", 5)  # 4 used above
        assert client.post("/voice/speak", headers=h, json={"text": "one more"}).status_code == 200
        limited = client.post("/voice/speak", headers=h, json={"text": "too many"})
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "voice_limit"
        # Signed out: nothing.
        client.post("/auth/sign-out")
        assert client.get("/voice", headers=h).status_code == 401
    finally:
        voice.use_http(None)
        voice.reset_limits()


def _invite_link(client, ws: str, email: str, role: str = "member") -> str:
    made = client.post(f"/workspaces/{ws}/invites", json={"email": email, "role": role})
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["emailed"] is False and body["link"].startswith("http://web.test/join/")  # mail is off in tests
    return body["link"].rsplit("/", 1)[1]


def test_invites_roles_and_leaving(cloud):
    from kohda.cloud import mail

    client, sign_in, _ = cloud
    mail.outbox.clear()
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "Team"}).json()["id"]
    assert client.post(f"/workspaces/{ws}/invites", json={"email": "not-an-email"}).status_code == 422
    assert client.post(f"/workspaces/{ws}/invites", json={"email": "ann@example.test"}).status_code == 409  # already in
    token = _invite_link(client, ws, " Ben@Example.test ")
    sent = mail.outbox[-1]
    assert sent.to == "ben@example.test" and "Ann Lee invited you to Team" in sent.subject and token in sent.text
    assert [(i["email"], i["role"]) for i in client.get(f"/workspaces/{ws}/invites").json()] == [("ben@example.test", "member")]
    gone = _invite_link(client, ws, "cy@example.test")
    cy = next(i["id"] for i in client.get(f"/workspaces/{ws}/invites").json() if i["email"] == "cy@example.test")
    assert client.delete(f"/workspaces/{ws}/invites/{cy}").status_code == 204
    assert client.get(f"/invites/{gone}").status_code == 404

    client.post("/auth/sign-out")
    info = client.get(f"/invites/{token}").json()  # no sign-in needed to see what it's for
    assert info["workspaceName"] == "Team" and info["invitedBy"] == "Ann Lee" and info["email"] == "ben@example.test"
    assert client.post(f"/invites/{token}/accept").status_code == 401
    sign_in(client, Profile(provider="google", subject="g-other", email="other@example.test", name="Other"))
    assert client.post(f"/invites/{token}/accept").json()["error"]["code"] == "wrong_email"
    client.post("/auth/sign-out")
    sign_in(client, BEN)
    joined = client.post(f"/invites/{token}/accept")
    assert joined.status_code == 200 and joined.json()["role"] == "member"
    assert client.post(f"/invites/{token}/accept").status_code == 410  # used
    assert client.post(f"/workspaces/{ws}/invites", json={"email": "dee@example.test"}).status_code == 403  # members can't
    members = {m["email"]: m["id"] for m in client.get(f"/workspaces/{ws}/members").json()}
    assert client.patch(f"/workspaces/{ws}/members/{members['ben@example.test']}", json={"role": "admin"}).status_code == 403
    assert client.delete(f"/workspaces/{ws}/members/{members['ann@example.test']}").status_code == 409  # the owner stays

    client.post("/auth/sign-out")
    sign_in(client, ANN)
    ben = members["ben@example.test"]
    assert client.patch(f"/workspaces/{ws}/members/{ben}", json={"role": "owner"}).status_code == 422
    roles = client.patch(f"/workspaces/{ws}/members/{ben}", json={"role": "admin"}).json()
    assert {m["email"]: m["role"] for m in roles} == {"ann@example.test": "owner", "ben@example.test": "admin"}
    client.post("/auth/sign-out")
    sign_in(client, BEN)  # an admin invites members, not admins
    assert client.post(f"/workspaces/{ws}/invites", json={"email": "dee@example.test", "role": "admin"}).status_code == 403
    _invite_link(client, ws, "dee@example.test")
    assert client.delete(f"/workspaces/{ws}/members/{ben}").status_code == 204  # leaving
    assert client.get(f"/workspaces/{ws}").status_code == 404


def test_workspace_settings_start_all_on_with_no_limits(cloud):
    client, sign_in, model = cloud
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "Team"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    assert client.get(f"/workspaces/{ws}/settings").json() == {"messagesPerDay": None, "messagesPerChat": None,
                                                                "webSearch": True, "webFetch": True, "sandbox": True, "voice": True,
                                                                "images": True}
    assert client.get("/status", headers=h).json()["dailyLimit"] == 0  # 0 = no limit
    assert client.put(f"/workspaces/{ws}/settings", json={"messagesPerDay": 0}).status_code == 422
    saved = client.put(f"/workspaces/{ws}/settings", json={"messagesPerDay": 1, "voice": False}).json()
    assert saved["messagesPerDay"] == 1 and saved["voice"] is False and saved["webSearch"] is True
    assert client.get("/status", headers=h).json()["dailyLimit"] == 1
    model.replies.append(ai(text="One."))
    assert client.post("/ask", json={"text": "hi"}, headers=h).status_code == 200
    assert client.post("/ask", json={"text": "again"}, headers=h).status_code == 429  # the workspace's own limit
    assert client.get("/voice", headers=h).json() == {"transcribe": False, "speak": False, "off": True}
    assert client.post("/voice/speak", json={"text": "hi"}, headers=h).json()["error"]["code"] == "voice_off"
    other = client.post("/workspaces", json={"name": "Other"}).json()["id"]
    assert client.get("/status", headers={"X-Kohda-Workspace": other}).json()["dailyLimit"] == 0  # per workspace



def test_sign_in_cookie_follows_the_proxy_path(cloud, monkeypatch):
    """Behind the web app's /api proxy (local Vite, Vercel) the browser sees /api/auth/…, so the state cookie must too."""
    from kohda.core import config

    client, _, _ = cloud
    start = client.get("/auth/google/start", follow_redirects=False)
    assert "Path=/auth" in start.headers["set-cookie"]
    monkeypatch.setattr(config.settings(), "public_url", "https://kohda.example/api")
    start = client.get("/auth/google/start", follow_redirects=False)
    cookie = start.headers["set-cookie"]
    assert "Path=/api/auth" in cookie and "Secure" in cookie
    assert "redirect_uri=https%3A%2F%2Fkohda.example%2Fapi%2Fauth%2Fgoogle%2Fcallback" in start.headers["location"]


def test_kohda_makes_and_edits_images_after_confirm(cloud, monkeypatch):
    """make_image: a Confirm card, then OpenAI (faked) makes it; Gemini only when OpenAI can't; saved as the person's file."""
    import base64
    import json as jsonlib

    import httpx

    from kohda.attachments import image_maker
    from kohda.core import config

    client, sign_in, model = cloud
    s = config.settings()
    monkeypatch.setattr(s, "openai_api_key", "oa-key")
    monkeypatch.setattr(s, "gemini_api_key", "gem-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    seen: list[httpx.Request] = []
    openai_down = {"on": False}

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.openai.com":
            if openai_down["on"]:
                return httpx.Response(429, json={"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}})
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"PNG-new").decode()}], "output_format": "png"})
        picture = {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(b"PNG-gemini").decode()}}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [picture]}}]})

    image_maker.use_http(httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    try:
        paint = call("make_image", {"prompt": "A lighthouse at dusk, watercolor", "summary": "Make a watercolor lighthouse.",
                                    "name": "lighthouse"}, "c1")
        model.replies.extend([ai(paint), ai(text="Here it is.")])
        asked = client.post("/ask", headers=h, json={"text": "paint a lighthouse"}).json()
        assert "make_image" in model.bound[-1]
        assert seen == []  # nothing is made before Confirm
        pending = asked["pending"]
        assert pending[0]["label"] == "Make an image" and pending[0]["summary"] == "Make a watercolor lighthouse."
        thread = asked["id"]
        done = client.post(f"/threads/{thread}/confirm", headers=h).json()
        assert seen[-1].url.path == "/v1/images/generations" and seen[-1].headers["authorization"] == "Bearer oa-key"
        assert jsonlib.loads(seen[-1].content) == {"model": "gpt-image-2", "prompt": "A lighthouse at dusk, watercolor", "quality": "medium"}
        reply = done["messages"][-1]
        assert reply["text"] == "Here it is." and reply["images"][0]["name"] == "lighthouse.png"
        made = reply["images"][0]["id"]
        assert client.get(f"/uploads/{made}/content", params={"workspace": ws}).content == b"PNG-new"

        # Editing it while OpenAI is out of quota: Gemini makes it, from the image itself.
        openai_down["on"] = True
        edit = call("make_image", {"prompt": "Make the sky stormy", "image": made, "summary": "Make the sky stormy."}, "c2")
        model.replies.extend([ai(edit), ai(text="Stormier.")])
        asked = client.post("/ask", headers=h, json={"text": "stormy sky", "threadId": thread}).json()
        assert asked["pending"][0]["label"] == "Edit an image"
        done = client.post(f"/threads/{thread}/confirm", headers=h).json()
        assert seen[-2].url.path == "/v1/images/edits"  # OpenAI tried first, with the image
        gemini = jsonlib.loads(seen[-1].content)["contents"][0]["parts"]
        assert base64.b64decode(gemini[0]["inline_data"]["data"]) == b"PNG-new" and gemini[1]["text"] == "Make the sky stormy"
        edited = done["messages"][-1]["images"][0]
        assert edited["name"] == "edited-image.png"
        assert client.get(f"/uploads/{edited['id']}/content", params={"workspace": ws}).content == b"PNG-gemini"

        # The workspace switch takes the tool away.
        client.put(f"/workspaces/{ws}/settings", json={"images": False})
        model.replies.append(ai(text="ok"))
        client.post("/ask", headers=h, json={"text": "hi"})
        assert "make_image" not in model.bound[-1]
    finally:
        image_maker.use_http(None)



def test_image_errors_name_the_provider_that_failed(monkeypatch):
    """Only Gemini set up (no OpenAI key): the message says Gemini ran out, and that OpenAI wasn't tried."""
    import asyncio

    import httpx
    import pytest as pt

    from kohda.attachments import image_maker
    from kohda.core import config

    s = config.settings()
    monkeypatch.setattr(s, "openai_api_key", "")
    monkeypatch.setattr(s, "gemini_api_key", "gem-key")
    quota = httpx.Response(429, json={"error": {"message": "Quota exceeded for this model"}})
    image_maker.use_http(httpx.AsyncClient(transport=httpx.MockTransport(lambda r: quota)))
    try:
        with pt.raises(image_maker.ImageError) as got:
            asyncio.run(image_maker.produce("a blue car"))
    finally:
        image_maker.use_http(None)
    said = str(got.value)
    assert "Google (Gemini) reported no credit" in said and "OpenAI isn't set up on this Kohda, so it wasn't tried" in said


def test_connecting_google_apps_one_by_one_and_using_them(cloud, monkeypatch):
    """Gmail, Google Calendar and Google Drive are separate apps, each connected through the sign-in callback (state
    says 'connect' and which app) with only its own permissions. Then Kohda's tools read as the person and the two
    changes wait for Confirm. Google and GitHub are faked."""
    import json as jsonlib

    import httpx

    from kohda.cloud import connections
    from kohda.cloud.models import Tokens
    from kohda.connectors import http as apps_http
    from kohda.core import config

    client, sign_in, model = cloud
    s = config.settings()
    monkeypatch.setattr(s, "token_key", "test-token-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    listed = client.get(f"/workspaces/{ws}/connections").json()[:4]
    assert [c["provider"] for c in listed] == ["gmail", "google_calendar", "google_drive", "github"]
    assert [c["label"] for c in listed] == ["Gmail", "Google Calendar", "Google Drive", "GitHub"]
    assert all(c["available"] and c["account"] is None for c in listed) and listed[0]["group"] == "google"
    assert listed[3]["orgAccess"].startswith("https://github.com/settings/connections/applications/") and "orgAccess" not in listed[0]

    def start(app: str) -> dict:
        res = client.get(f"/connections/{app}/start", params={"workspace": ws, "next": f"/w/{ws}/chat"}, follow_redirects=False)
        assert res.status_code == 302
        return parse_qs(urlparse(res.headers["location"]).query)

    # Each app asks Google only for its own permissions, offline (a refresh token), back to the sign-in callback.
    cal, mail = start("google_calendar"), start("gmail")
    assert "calendar.events" in cal["scope"][0] and "gmail" not in cal["scope"][0] and "drive" not in cal["scope"][0]
    assert "gmail.compose" in mail["scope"][0] and "calendar" not in mail["scope"][0] and mail["access_type"] == ["offline"]
    assert mail["prompt"] == ["select_account consent"]  # they pick the account, so a second one can be added
    assert cal["redirect_uri"] == ["http://testserver/auth/google/callback"]
    assert client.get("/connections/google_calendar/start", params={"workspace": "wsp_other"}, follow_redirects=False).status_code == 404
    assert client.get("/connections/google/start", params={"workspace": ws}, follow_redirects=False).status_code == 404

    async def exchange(app, code):
        assert code == "the-code"
        return "ann@gmail.test", app, Tokens(access="g-access", refresh="g-refresh", expires_at=None)

    monkeypatch.setattr(connections, "exchange", exchange)
    for app in ("google_calendar", "gmail"):  # one at a time, like a browser (each start sets its own one-time cookie)
        where = start(app)
        back = client.get("/auth/google/callback", params={"code": "the-code", "state": where["state"][0]}, follow_redirects=False)
        assert back.headers["location"] == f"http://web.test/w/{ws}/chat?connected={app}"
    # A GitHub connect link can't come back through Google's callback.
    hub = parse_qs(urlparse(client.get("/connections/github/start", params={"workspace": ws}, follow_redirects=False)
                            .headers["location"]).query)
    assert hub["prompt"] == ["select_account"]  # GitHub asks which account too
    wrong = client.get("/auth/google/callback", params={"code": "the-code", "state": hub["state"][0]}, follow_redirects=False)
    assert "connected=" not in wrong.headers["location"]
    listed = {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}
    assert listed["gmail"]["account"] == listed["google_calendar"]["account"] == "ann@gmail.test"
    assert listed["google_drive"]["account"] is None and listed["github"]["account"] is None
    cancelled = client.get("/connections/github/start", params={"workspace": ws}, follow_redirects=False)
    state = parse_qs(urlparse(cancelled.headers["location"]).query)["state"][0]
    no = client.get("/auth/github/callback", params={"error": "access_denied", "state": state}, follow_redirects=False)
    assert no.headers["location"].startswith(f"http://web.test/w/{ws}/settings?connect_error=You+cancelled")

    seen: list[httpx.Request] = []

    def google_api(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["authorization"] == "Bearer g-access"
        if request.url.path.endswith("/events") and request.method == "GET":
            return httpx.Response(200, json={"timeZone": "Asia/Karachi", "items": [
                {"id": "e1", "summary": "Showing at 12 Oak St", "start": {"dateTime": "2026-12-24T15:00:00+05:00"},
                 "end": {"dateTime": "2026-12-24T16:00:00+05:00"}}]})
        if request.url.path.endswith("/drafts"):
            return httpx.Response(200, json={"id": "d1"})
        return httpx.Response(404, json={"error": {"message": "no"}})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(google_api)))
    try:
        # Reading the calendar runs at once; only the connected apps' tools (and connect_account) are offered.
        model.replies.extend([ai(call("calendar_events", {}, "r1")), ai(text="You have a showing at 3.")])
        asked = client.post("/ask", headers=h, json={"text": "what's on my calendar?"}).json()
        bound = model.bound[-1]
        assert "calendar_events" in bound and "gmail_draft" in bound and "connect_account" in bound
        assert "drive_search" not in bound and "github_get" not in bound
        assert "Showing at 12 Oak St" in str(model.seen[-1][-1].content)
        assert "Checked your calendar" in asked["messages"][-1]["steps"]

        # A draft waits for Confirm, and is never sent.
        draft = {"to": ["bob@example.test"], "subject": "Friday", "body": "See you at 3.", "summary": "Draft an email to Bob about Friday."}
        model.replies.extend([ai(call("gmail_draft", {**draft, "to": ["not-an-email"]}, "d0")),
                              ai(call("gmail_draft", draft, "d1")), ai(text="Saved as a draft.")])
        asked = client.post("/ask", headers=h, json={"text": "email bob", "threadId": asked["id"]}).json()
        assert asked["pending"][0]["label"] == "Write an email draft" and not any(r.url.path.endswith("/drafts") for r in seen)
        client.post(f"/threads/{asked['id']}/confirm", headers=h)
        sent = next(r for r in seen if r.url.path.endswith("/drafts"))
        raw = jsonlib.loads(sent.content)["message"]["raw"]
        import base64

        mail = base64.urlsafe_b64decode(raw).decode()
        assert "To: bob@example.test" in mail and "Subject: Friday" in mail

        # Drive isn't connected: connect_account puts a Connect button under the reply, back to this chat.
        model.replies.extend([ai(call("connect_account", {"provider": "google_drive"}, "c1")), ai(text="Tap the button to connect.")])
        asked = client.post("/ask", headers=h, json={"text": "find my lease docs", "threadId": asked["id"]}).json()
        button = asked["messages"][-1]["buttons"][0]
        assert button["label"] == "Connect Google Drive"
        assert button["value"].startswith("/connections/google_drive/start?workspace=")
        assert f"%2Fw%2F{ws}%2Fchat%2F{asked['id']}" in button["value"]
    finally:
        apps_http.use_http(None)

    # Disconnecting Gmail leaves the calendar connected.
    assert client.delete(f"/workspaces/{ws}/connections/github").status_code == 404
    assert client.delete(f"/workspaces/{ws}/connections/gmail").status_code == 204
    listed = {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}
    assert listed["gmail"]["account"] is None and listed["google_calendar"]["account"] == "ann@gmail.test"


def test_several_google_accounts(cloud, monkeypatch):
    """Two Gmail accounts: the model can pick one, looks say where they came from, and a draft is tied to an account
    before Confirm, even if the default changes in between."""
    import json as jsonlib
    from urllib.parse import parse_qs, urlparse

    import httpx

    from kohda.cloud import connections
    from kohda.cloud.models import Tokens
    from kohda.connectors import http as apps_http
    from kohda.core import config

    client, sign_in, model = cloud
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    path = f"/workspaces/{ws}/connections/gmail"

    async def exchange(app, code):
        return f"{code}@x.test", app, Tokens(access=f"{code}-access", refresh="r", expires_at=None)

    monkeypatch.setattr(connections, "exchange", exchange)

    def connect(who: str) -> None:
        went = client.get("/connections/gmail/start", params={"workspace": ws}, follow_redirects=False).headers["location"]
        client.get("/auth/google/callback", params={"code": who, "state": parse_qs(urlparse(went).query)["state"][0]},
                   follow_redirects=False)

    def gmail() -> dict:
        return next(c for c in client.get(f"/workspaces/{ws}/connections").json() if c["provider"] == "gmail")

    seen: list[httpx.Request] = []

    def google_api(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "d1"} if request.method == "POST" else {"messages": []})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(google_api)))
    try:
        connect("work")
        model.replies.extend([ai(call("gmail_search", {"query": "a"}, "s0")), ai(text="None.")])
        client.post("/ask", headers=h, json={"text": "any mail?"})
        assert str(model.seen[-1][-1].content) == "No emails match."  # one account: nothing extra to say
        connect("home")
        assert gmail()["several"] and [(a["account"], a["default"]) for a in gmail()["accounts"]] == [
            ("work@x.test", True), ("home@x.test", False)]

        model.replies.extend([ai(call("gmail_search", {"query": "a", "account": "Home@x.test"}, "s1"),
                                 call("gmail_search", {"query": "a", "account": "who@x.test"}, "s2")), ai(text="None.")])
        asked = client.post("/ask", headers=h, json={"text": "any mail at home?"}).json()
        assert seen[-1].headers["authorization"] == "Bearer home-access"
        got = " ".join(str(m.content) for m in model.seen[-1][-2:])
        assert "In home@x.test:" in got and "who@x.test isn't connected. Connected here: work@x.test, home@x.test" in got

        draft = {"to": ["bob@example.test"], "subject": "Hi", "body": "Hello.", "summary": "Draft an email to Bob."}
        model.replies.extend([ai(call("gmail_draft", draft, "d1")), ai(text="Saved.")])
        asked = client.post("/ask", headers=h, json={"text": "email bob", "threadId": asked["id"]}).json()
        assert asked["pending"][0]["fields"][0] == ["Account", "work@x.test"] and ["To", "bob@example.test"] in asked["pending"][0]["fields"]
        assert client.put(f"{path}/default", json={"account": "home@x.test"}).status_code == 204
        assert client.put(f"{path}/default", json={"account": "who@x.test"}).status_code == 404
        client.post(f"/threads/{asked['id']}/confirm", headers=h)
        assert seen[-1].method == "POST" and seen[-1].headers["authorization"] == "Bearer work-access"  # what the card said
        assert "authuser=work%40x.test" in jsonlib.dumps([str(m.content) for m in model.seen[-1]])
        assert gmail()["account"] == "home@x.test"

        # Gone between the card and Confirm: nothing is written from another account.
        model.replies.extend([ai(call("gmail_draft", draft, "d2")), ai(text="It isn't connected any more.")])
        asked = client.post("/ask", headers=h, json={"text": "again", "threadId": asked["id"]}).json()
        assert client.delete(path, params={"account": "home@x.test"}).status_code == 204
        before = len(seen)
        client.post(f"/threads/{asked['id']}/confirm", headers=h)
        assert len(seen) == before and "home@x.test" in str(model.seen[-1][-1].content)
        assert [(a["account"], a["default"]) for a in gmail()["accounts"]] == [("work@x.test", True)]
    finally:
        apps_http.use_http(None)


def test_key_apps_coming_soon_and_follow_up_boss_tools(cloud, monkeypatch):
    """Follow Up Boss and Lofty connect with a pasted key (checked first, kept encrypted); dotloop shows "not set up"
    without its keys; the Hub's other apps are listed as coming soon. Then Follow Up Boss reads at once and a new lead
    waits for Confirm."""
    import base64
    import json as jsonlib

    import httpx

    from kohda.cloud import connections
    from kohda.connectors import http as apps_http
    from kohda.core import config

    client, sign_in, model = cloud
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    listed = {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}
    assert listed["followupboss"]["kind"] == "key" and listed["followupboss"]["available"] and "Admin" in listed["followupboss"]["help"]
    assert listed["lofty"]["kind"] == "key" and listed["dotloop"]["kind"] == "oauth" and not listed["dotloop"]["available"]
    soon = [c["label"] for c in listed.values() if c["kind"] == "soon"]
    assert soon == ["connectMLS", "ShowingTime", "reZEN (Real)", "Zenlist", "Giraffe360", "Canva", "Crexi", "CoStar"]
    assert client.post(f"/workspaces/{ws}/connections/connectmls", json={"key": "abcdefgh"}).status_code == 404
    assert client.post(f"/workspaces/{ws}/connections/gmail", json={"key": "abcdefgh"}).status_code == 404
    assert client.get("/connections/dotloop/start", params={"workspace": ws}, follow_redirects=False).status_code == 501
    assert client.get("/connections/followupboss/start", params={"workspace": ws}, follow_redirects=False).status_code == 404
    assert client.get("/auth/dotloop/callback", params={"code": "x"}, follow_redirects=False).status_code == 404

    async def verify(app, key):
        if key != "fub-good-key":
            raise connections.ConnectError("Follow Up Boss didn't accept that API key.")
        return "ann@fub.test (Ann Realty)"

    monkeypatch.setattr(connections, "verify_key", verify)
    bad = client.post(f"/workspaces/{ws}/connections/followupboss", json={"key": "wrong-key-1"})
    assert bad.status_code == 400 and "didn't accept" in bad.json()["error"]["message"]
    ok = client.post(f"/workspaces/{ws}/connections/followupboss", json={"key": "fub-good-key"})
    assert ok.json() == {"provider": "followupboss", "account": "ann@fub.test (Ann Realty)"}
    listed = {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}
    assert listed["followupboss"]["account"] == "ann@fub.test (Ann Realty)" and listed["lofty"]["account"] is None

    seen: list[httpx.Request] = []

    def fub_api(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["authorization"] == "Basic " + base64.b64encode(b"fub-good-key:").decode()
        if request.url.path == "/v1/people":
            return httpx.Response(200, json={"people": [{"id": 7, "name": "Carla Diaz", "stage": "Lead"}]})
        if request.url.path == "/v1/events":
            return httpx.Response(201, json={"id": 8})
        return httpx.Response(404, json={"errorMessage": "no"})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(fub_api)))
    try:
        model.replies.extend([ai(call("fub_get", {"path": "/people?sort=-created&limit=5"}, "f1")), ai(text="Carla is new.")])
        asked = client.post("/ask", headers=h, json={"text": "who are my newest leads?"}).json()
        assert "fub_get" in model.bound[-1] and "lofty_get" not in model.bound[-1]
        assert "Carla Diaz" in str(model.seen[-1][-1].content) and "Checked Follow Up Boss" in asked["messages"][-1]["steps"]

        lead = {"first_name": "Dan", "last_name": "Cho", "email": "dan@example.test", "type": "Seller Inquiry",
                "message": "Wants to sell 4 Elm St", "summary": "Add Dan Cho as a seller lead."}
        model.replies.extend([ai(call("fub_add_lead", {"first_name": "Dan", "summary": "x"}, "l0")),
                              ai(call("fub_add_lead", lead, "l1")), ai(text="Added.")])
        asked = client.post("/ask", headers=h, json={"text": "add Dan", "threadId": asked["id"]}).json()
        assert asked["pending"][0]["label"] == "Add a lead to Follow Up Boss"
        assert not any(r.url.path == "/v1/events" for r in seen)
        client.post(f"/threads/{asked['id']}/confirm", headers=h)
        sent = jsonlib.loads(next(r for r in seen if r.url.path == "/v1/events").content)
        assert sent["person"] == {"firstName": "Dan", "lastName": "Cho", "emails": [{"value": "dan@example.test"}]}
        assert sent["type"] == "Seller Inquiry" and sent["system"] == "Kohda"

        # Lofty isn't connected: its Connect button opens Settings with the key form.
        model.replies.extend([ai(call("connect_account", {"provider": "lofty"}, "c1")), ai(text="Paste your key there.")])
        asked = client.post("/ask", headers=h, json={"text": "check lofty", "threadId": asked["id"]}).json()
        button = asked["messages"][-1]["buttons"][0]
        assert button["label"] == "Connect Lofty" and button["value"] == f"/w/{ws}/settings?connect=lofty"
    finally:
        apps_http.use_http(None)

    assert client.delete(f"/workspaces/{ws}/connections/followupboss").status_code == 204


def test_read_only_apps_only_read_their_own_paths():
    import asyncio

    import pytest as pt

    from kohda.connectors import dotloop, followupboss, lofty
    from kohda.connectors.http import ToolError

    for tool, bad in ((followupboss.fub_get, "/people/../users"), (followupboss.fub_get, "/webhooks"),
                      (lofty.lofty_get, "/v2/leads"), (lofty.lofty_get, "https://evil.test/v1.0/leads"),
                      (dotloop.dotloop_get, "/oauth/token"), (dotloop.dotloop_get, "/profile/1/../../x")):
        with pt.raises(ToolError):
            asyncio.run(tool(None, {"path": bad}))
    assert followupboss.ALLOWED.match("/people?email=a%40b.test&limit=5") and followupboss.ALLOWED.match("/people/12")
    assert lofty.ALLOWED.match("/v1.0/leads?phone=7735551234&limit=5") and lofty.ALLOWED.match("/v1.0/leads/99")
    assert dotloop.ALLOWED.match("/profile/4/loop/77/tasklist/3/task") and dotloop.ALLOWED.match("/account")


def test_github_reads_only_the_allowed_paths(monkeypatch):
    import asyncio

    import pytest as pt

    from kohda.connectors import github
    from kohda.connectors.http import ToolError

    for bad in ("/admin/users", "/repos/a/b/../../user", "https://evil.test", "/applications/x/grant"):
        with pt.raises(ToolError):
            asyncio.run(github.github_get(None, {"path": bad}))
    for good in ("/user/repos?sort=updated", "/repos/me/todo/contents/src/app.py?ref=main", "/search/code?q=x+repo:me/todo"):
        assert github.ALLOWED.match(good)


PIECE = {"kind": "postcard", "to": {"name": "Jo Buyer", "line1": "1 Oak St", "city": "Chicago", "state": "il", "zip": "60614"},
         "from": {"name": "Ann", "line1": "2 Elm St", "city": "Evanston", "state": "IL", "zip": "60201"},
         "headline": "Thank you <3", "message": "Dear Jo,\nThanks & see you soon."}


def test_lob_proofs_are_free_and_real_mail_waits_for_confirm(cloud, monkeypatch):
    import base64
    import json as jsonlib

    import httpx

    from kohda.cloud import connections
    from kohda.connectors import http as apps_http
    from kohda.core import config

    client, sign_in, model = cloud
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    h, link = {"X-Kohda-Workspace": ws}, f"/workspaces/{ws}/connections/lob"

    async def verify(app, key):
        if "bad" in key:
            raise connections.ConnectError("Lob didn't accept that API key.")
        return ""

    monkeypatch.setattr(connections, "verify_key", verify)
    said = lambda **keys: client.post(link, json=keys).json()  # noqa: E731
    assert "publishable" in said(key="test_pub_abcdef1234")["error"]["message"]
    assert "starts with test_" in said(key="live_abcdefgh1234")["error"]["message"]
    assert said(key="test_abcdefgh1234", second="live_badbadbad99")["error"]["message"].startswith("Live key:")
    assert client.post(f"/workspaces/{ws}/connections/lofty", json={"key": "lofty-key-1", "second": "x"}).status_code == 400
    assert said(key="test_abcdefgh1234")["account"] == "Test key only, ending 1234"

    seen: list[tuple[str, httpx.Request]] = []
    flaky = [True]

    def lob_api(request: httpx.Request) -> httpx.Response:
        key = base64.b64decode(request.headers["authorization"].split()[1]).decode().rstrip(":")
        seen.append((key, request))
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "psc_1", "to": {"name": "Jo Buyer"}, "front": "x" * 9000,
                                                       "tracking_events": [{"name": "In Transit", "time": "2026-12-30"}]}]})
        if key.startswith("live_") and flaky:
            flaky.clear()
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={"id": "psc_9", "url": "https://lob.test/p.pdf", "expected_delivery_date": "2027-01-06"})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(lob_api)))
    mail = {**PIECE, "summary": "Mail a thank-you postcard to Jo. Lob bills you."}
    try:
        model.replies.extend([ai(call("lob_proof", PIECE, "p1")), ai(call("lob_mail", mail, "m0")), ai(text="Here's the proof.")])
        asked = client.post("/ask", headers=h, json={"text": "thank Jo by post"}).json()
        assert not asked["pending"] and "Only their Lob test key" in str(model.seen[-1][-1].content)
        assert [k for k, _ in seen] == ["test_abcdefgh1234"] and "Made a proof with Lob" in asked["messages"][-1]["steps"]
        sent = jsonlib.loads(seen[0][1].content)
        assert sent["to"]["address_state"] == "IL" and sent["size"] == "4x6"
        assert "Thank you &lt;3" in sent["front"] and "Thanks &amp; see you" in sent["back"]

        assert said(key="test_abcdefgh1234", second="live_abcdefgh9876")["account"] == "Live key ending 9876"
        seen.clear()
        model.replies.extend([ai(call("lob_mail", mail, "m1")), ai(text="Mailed.")])
        asked = client.post("/ask", headers=h, json={"text": "mail it", "threadId": asked["id"]}).json()
        card = asked["pending"][0]
        assert "Lob bills" in card["label"] and ["Message", PIECE["message"]] in [list(f) for f in card["fields"]] and not seen
        client.post(f"/threads/{asked['id']}/confirm", headers=h)
        assert [k for k, _ in seen] == ["live_abcdefgh9876"] * 2  # the first try timed out
        assert len({r.headers["idempotency-key"] for _, r in seen}) == 1  # so Lob mails one card, not two

        model.replies.extend([ai(call("lob_get", {"path": "/postcards?limit=5"}, "g1")), ai(text="On its way.")])
        client.post("/ask", headers=h, json={"text": "where is it?", "threadId": asked["id"]})
        told = str(model.seen[-1][-1].content)
        assert "In Transit" in told and "xxxx" not in told and seen[-1][0].startswith("live_")
    finally:
        apps_http.use_http(None)


def test_lob_refuses_what_it_could_not_print():
    from kohda.connectors import lob

    assert lob._check(PIECE) is None
    letter = {**{k: v for k, v in PIECE.items() if k != "headline"}, "kind": "letter"}
    assert lob._check(letter) is None and lob._piece(letter)["address_placement"] == "top_first_page"
    for change, why in (({"to": {**PIECE["to"], "zip": "6061"}}, "ZIP"), ({"from": None}, "return address"), ({"message": "word " * 400}, "too long"),
                        ({"message": "a\n" * 30}, "too long"), ({"headline": ""}, "headline or a picture"), ({"size": "5x5"}, "size must"),
                        ({"image_url": 'https://a.test/x.png" onload="x'}, "public https")):
        assert why in (lob._check({**PIECE, **change}) or ""), change
    assert not lob.ALLOWED.match("/postcards/../addresses") and not lob.ALLOWED.match("/bank_accounts") and lob.ALLOWED.match("/letters/ltr_1a")
