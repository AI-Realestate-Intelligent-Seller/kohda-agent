"""Standalone Kohda (KOHDA_MODE=cloud): sign-in, sessions, workspaces, and chat routes scoped to a workspace member."""

from __future__ import annotations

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
    assert client.get("/auth/providers").json() == {"google": True, "github": True, "dev": False}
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


def test_dev_sign_in_is_local_development_only(cloud, monkeypatch):
    from kohda.core import config

    client, _, _ = cloud
    s = config.settings()
    monkeypatch.setattr(s, "env", "production")
    assert client.post("/auth/dev/sign-in", json={"email": "dev@example.test"}).status_code == 404
    monkeypatch.setattr(s, "env", "development")
    assert client.post("/auth/dev/sign-in", json={"email": "dev@example.test"}).status_code == 404  # not on localhost
    monkeypatch.setattr(s, "public_url", "http://localhost:5174/api")
    assert client.get("/auth/providers").json()["dev"] is True
    assert client.post("/auth/dev/sign-in", json={"email": "dev@example.test", "name": "Dev"}).status_code == 204
    assert client.get("/auth/me").json()["user"]["name"] == "Dev"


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
    assert client.get("/voice", headers=h).json() == {"transcribe": False, "speak": False}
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
