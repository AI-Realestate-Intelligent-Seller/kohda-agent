"""Slack (Phase 6), end to end with a fake Slack and a scripted Claude: request signing, Add to Slack, a DM answered as
the member (loader → answer), a change approved with the card's button, strangers and other people's buttons refused,
a shared channel without the person's own apps, uninstalling, and the person's own Slack connection."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
from fakes import ai, call
from test_projects_api import ANN, BEN, _team, cloud  # noqa: F401  (the fixture)

from kohda.slack import blocks, bot
from kohda.slack.client import valid_signature

SECRET = "0123456789abcdef0123456789abcdef"


def _headers(raw: bytes, secret: str = SECRET, ts: int | None = None) -> dict:
    ts = ts or int(time.time())
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + raw, hashlib.sha256).hexdigest()
    return {"x-slack-request-timestamp": str(ts), "x-slack-signature": sig}


def test_signatures():
    raw = b'{"type":"url_verification"}'
    h = _headers(raw)
    assert valid_signature(SECRET, raw, h["x-slack-request-timestamp"], h["x-slack-signature"])
    assert not valid_signature(SECRET, raw + b" ", h["x-slack-request-timestamp"], h["x-slack-signature"])
    old = _headers(raw, ts=int(time.time()) - 600)
    assert not valid_signature(SECRET, raw, old["x-slack-request-timestamp"], old["x-slack-signature"])
    assert not valid_signature(SECRET, raw, None, None)


def test_markdown_becomes_slack():
    out = blocks.to_mrkdwn("## Leads\n**Two** new, see [the list](/w/x/chat) & *soon*\n- one")
    assert out == "*Leads*\n*Two* new, see </w/x/chat|the list> &amp; _soon_\n•  one"
    linked = blocks.to_mrkdwn("[a](/w/1)", lambda u: "https://web.test" + u)
    assert linked == "<https://web.test/w/1|a>"
    table = blocks.text_blocks("Here:\n| A | B |\n|---|---|\n| 1 | 2 |\nend")
    assert [b["type"] for b in table] == ["section", "table", "section"]
    card = blocks.pending_blocks("t1", [{"label": "Post a message in Slack", "summary": "Post hi in #general", "fields": [["Text", "hi"]]}])
    approve = card[-1]["elements"][0]
    assert approve["action_id"] == "kohda_confirm" and approve["style"] == "danger" and "confirm" in approve


def test_the_approval_card_shows_everything_it_runs():
    sql = "update orders set note = '*a* <b> ```' where id in (" + ", ".join(str(i) for i in range(400)) + ")"
    fields = [["Database", "shop"], ["Sql", sql], *[[f"F{i}", str(i)] for i in range(12)]]
    card = blocks.pending_blocks("t1", [{"label": "Change the app's data", "summary": "Set a note", "fields": fields}])
    whole = "".join(b["elements"][0]["elements"][0]["text"] for b in card if b["type"] == "rich_text")
    assert whole == sql and card[-1]["elements"][0]["action_id"] == "kohda_confirm"
    assert [len(b["fields"]) for b in card if b.get("fields")] == [10, 3]
    # More than Slack can show: it can't be approved from here.
    long = blocks.pending_blocks("t1", [{"label": f"Change {i}", "fields": [["Sql", "x"]]} for i in range(30)])
    assert len(long) <= 50 and [b["action_id"] for b in long[-1]["elements"]] == ["kohda_cancel"]


class FakeSlack:
    """Slack's Web API: records each call, answers like Slack."""

    def __init__(self):
        self.calls: list[tuple[str, dict, str]] = []
        self.people = {"U_ANN": ANN.email, "U_BEN": BEN.email, "U_EVE": "eve@elsewhere.test"}
        self.n = 0
        self.thread: list[dict] = []  # what conversations.replies gives
        self.refuse: set[str] = set()  # methods that answer ok: false

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        ctype = request.headers.get("content-type", "")
        body = json.loads(request.content or b"{}") if "json" in ctype else {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((method, body, request.headers.get("authorization", "")))
        if method in self.refuse:
            return httpx.Response(200, json={"ok": False, "error": "refused"})
        if method == "conversations.replies":
            return httpx.Response(200, json={"ok": True, "messages": self.thread})
        if method == "oauth.v2.access":
            return httpx.Response(200, json={"ok": True, "access_token": "xoxb-team", "token_type": "bot", "scope": "chat:write",
                                             "bot_user_id": "U_BOT", "team": {"id": "T_ONE", "name": "Acme"}})
        if method == "users.info":
            email = self.people.get(body.get("user"))
            return httpx.Response(200, json={"ok": True, "user": {"id": body.get("user"), "profile": {"email": email, "display_name": body.get("user", "")[2:].title()}}})
        if method == "users.list":
            return httpx.Response(200, json={"ok": True, "members": [
                {"id": u, "profile": {"email": e}} for u, e in self.people.items()]})
        if method == "conversations.open":
            return httpx.Response(200, json={"ok": True, "channel": {"id": "D_" + body["users"]}})
        if method == "chat.postMessage":
            self.n += 1
            return httpx.Response(200, json={"ok": True, "ts": f"200.{self.n}"})
        if method == "auth.test":
            return httpx.Response(200, json={"ok": True, "team_id": "T_ONE", "user_id": "U_BOT"})
        return httpx.Response(200, json={"ok": True})

    def said(self, method: str) -> list[dict]:
        return [b for m, b, _ in self.calls if m == method]


@pytest.fixture
def slack(cloud, monkeypatch):  # noqa: F811
    from kohda.connectors import http as apps_http
    from kohda.core import config

    s = config.settings()
    for key, value in {"slack_client_id": "s-id", "slack_client_secret": "s-secret", "slack_signing_secret": SECRET,
                       "token_key": "test-token-key", "slack_bot_token": "", "slack_bot_workspace": ""}.items():
        monkeypatch.setattr(s, key, value)
    fake = FakeSlack()
    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(fake)))
    bot.background = False
    try:
        yield (*cloud, fake)
    finally:
        bot.background = True
        apps_http.use_http(None)


def _event(client, event: dict, team: str = "T_ONE", **extra) -> httpx.Response:
    raw = json.dumps({"type": "event_callback", "team_id": team, "event": event, **extra}).encode()
    return client.post("/slack/events", content=raw, headers=_headers(raw))


def _click(client, action_id: str, value: str, user: str, ts: str = "200.9") -> httpx.Response:
    payload = {"type": "block_actions", "team": {"id": "T_ONE"}, "user": {"id": user}, "channel": {"id": "D_ANN"},
               "message": {"ts": ts, "blocks": []}, "actions": [{"action_id": action_id, "value": value}]}
    raw = urlencode({"payload": json.dumps(payload)}).encode()
    return client.post("/slack/actions", content=raw, headers={**_headers(raw), "content-type": "application/x-www-form-urlencoded"})


def _install(client, ws: str) -> None:
    start = client.get("/slack/install/start", params={"workspace": ws}, follow_redirects=False)
    assert start.status_code == 302
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert "app_mentions:read" in q["scope"][0] and q["redirect_uri"] == ["http://testserver/auth/slack/callback"]
    # Slack may come back on another address (ngrok) than the page that started it: no cookies there at all.
    kept = dict(client.cookies)
    client.cookies.clear()
    forged = client.get("/auth/slack/callback", params={"code": "c", "state": q["state"][0][:-2] + "xx"}, follow_redirects=False)
    assert "slack=connected" not in forged.headers.get("location", "")
    # … and be finished by another Kohda server, whose own setting differs: Slack gets the address the start used.
    from kohda.core import config
    mp = pytest.MonkeyPatch()
    mp.setattr(config.settings(), "slack_redirect_uri", "https://other.test/auth/slack/callback")
    back = client.get("/auth/slack/callback", params={"code": "c", "state": q["state"][0]}, follow_redirects=False)
    mp.undo()
    assert back.headers["location"].startswith(f"http://web.test/w/{ws}/settings?slack=connected&team=Acme&welcomed=2")
    client.cookies.update(kept)


def test_add_to_slack_and_chat_in_a_dm(slack):
    client, sign_in, model, fake = slack
    ws = _team(client, sign_in)
    # The URL check, and a request that isn't signed by Slack.
    raw = json.dumps({"type": "url_verification", "challenge": "abc"}).encode()
    assert client.post("/slack/events", content=raw, headers=_headers(raw)).json() == {"challenge": "abc"}
    assert client.post("/slack/events", content=raw, headers=_headers(raw, secret="f" * 32)).status_code == 401

    # Only owners and admins add it; Ben (a member) can't.
    sign_in(client, BEN)
    assert client.get("/slack/install/start", params={"workspace": ws}, follow_redirects=False).status_code == 403
    sign_in(client, ANN)
    _install(client, ws)
    assert fake.said("oauth.v2.access")[-1]["redirect_uri"] == "http://testserver/auth/slack/callback"
    assert {d["channel"] for d in fake.said("chat.postMessage")} == {"D_U_ANN", "D_U_BEN"}  # the welcome DMs
    listed = client.get(f"/workspaces/{ws}/slack").json()
    assert listed["eventsUrl"] == "http://testserver/slack/events" and listed["workspaces"][0]["teamName"] == "Acme"
    assert "xoxb" not in json.dumps(listed)

    # A DM: a loader, then the answer in its place, as Ann.
    fake.calls.clear()
    model.replies.append(ai(text="**Two** new leads today."))
    assert _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": "100.1",
                           "text": "how many leads?"}).status_code == 200
    posted = fake.said("chat.postMessage")
    assert posted[0]["text"].startswith(":hourglass_flowing_sand:") and posted[0]["thread_ts"] == "100.1"
    answer = fake.said("chat.update")[-1]
    assert answer["blocks"][0]["text"]["text"] == "*Two* new leads today."
    assert "Asked by Ann Lee (owner" in str(model.seen[-1][-1].content)
    assert [b["name"] for b in fake.said("reactions.add")] == ["eyes", "white_check_mark"]
    assert all(auth == "Bearer xoxb-team" for m, _, auth in fake.calls if m != "users.info") and fake.calls

    # Slack's retry of the same event does nothing.
    raw = json.dumps({"type": "event_callback", "team_id": "T_ONE", "event": {"type": "message"}}).encode()
    assert client.post("/slack/events", content=raw, headers={**_headers(raw), "x-slack-retry-num": "1"}).status_code == 200

    # Someone whose Slack email isn't in the workspace.
    fake.calls.clear()
    _event(client, {"type": "message", "channel_type": "im", "channel": "D_EVE", "user": "U_EVE", "ts": "101.1", "text": "hi"})
    assert "isn't a member" in fake.said("chat.postMessage")[0]["text"]

    # Uninstalled in Slack: the token is gone and events are ignored.
    _event(client, {"type": "app_uninstalled"})
    assert client.get(f"/workspaces/{ws}/slack").json()["workspaces"] == []


def test_a_change_waits_for_the_button_and_channels_stay_private(slack, monkeypatch):
    from kohda.cloud.models import Tokens

    client, sign_in, model, fake = slack
    ws = _team(client, sign_in)
    _install(client, ws)
    # Ann's own Slack connection (a user token), saved as a callback would.
    repo = client.app.state.cloud
    import asyncio

    ann = next(m for m in asyncio.run(_members(repo, ws)) if m.user.email == ANN.email)
    asyncio.run(repo.save_connection(ws, ann.user.id, "slack", "ann in Acme", "", Tokens("xoxp-ann", None, None), "test-token-key"))

    # In a DM, Kohda can use her Slack; a post waits for Approve.
    fake.calls.clear()
    post = {"channel": "C0GENERAL1", "text": "Standup moved to 10", "channel_name": "#general", "summary": "Post in #general that standup moved."}
    model.replies.extend([ai(call("slack_post", post, "p1")), ai(text="Ready to post. Approve it below.")])
    _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": "300.1", "text": "tell #general"})
    assert "slack_search" in model.bound[-1] and "slack_post" in model.bound[-1]
    card = next(p for p in fake.said("chat.postMessage") if p.get("blocks") and p["blocks"][0]["type"] == "header")
    approve = card["blocks"][-1]["elements"][0]
    assert approve["action_id"] == "kohda_confirm" and not any(a == "Bearer xoxp-ann" for _, _, a in fake.calls)

    # Ben can't click Ann's button.
    fake.calls.clear()
    _click(client, "kohda_confirm", approve["value"], "U_BEN")
    assert "Only <@U_ANN>" in fake.said("chat.postMessage")[0]["text"]

    # Ann approves: the card shows who decided, and the message goes out with her own token.
    fake.calls.clear()
    model.replies.append(ai(text="Posted."))
    _click(client, "kohda_confirm", approve["value"], "U_ANN")
    sent = [(b, a) for m, b, a in fake.calls if m == "chat.postMessage" and a == "Bearer xoxp-ann"]
    assert sent and sent[0][0]["channel"] == "C0GENERAL1" and sent[0][0]["text"] == "Standup moved to 10"
    assert any("Approved by *Ann Lee*" in json.dumps(u) for u in fake.said("chat.update"))

    # A mention in a shared channel: others read it, so none of her own apps.
    model.replies.append(ai(text="Hi all."))
    _event(client, {"type": "app_mention", "channel": "C0GENERAL1", "user": "U_ANN", "ts": "400.1", "text": "<@U_BOT> hello"})
    assert "slack_search" not in model.bound[-1] and "connect_account" not in model.bound[-1]
    # A plain channel message that isn't in one of the bot's threads is ignored.
    seen = len(model.seen)
    _event(client, {"type": "message", "channel": "C0GENERAL1", "user": "U_ANN", "ts": "401.1", "text": "lunch?"})
    assert len(model.seen) == seen
    # In a channel Kohda waits to be mentioned, in its own thread too, and by the person who started it.
    fake.calls.clear()
    _event(client, {"type": "message", "channel": "C0GENERAL1", "user": "U_ANN", "ts": "401.5", "thread_ts": "400.1", "text": "thanks"})
    assert len(model.seen) == seen and not fake.calls
    # Ben can go on in Ann's thread: as himself, with a chat of his own.
    _event(client, {"type": "message", "channel": "C0GENERAL1", "user": "U_BEN", "ts": "402.1", "thread_ts": "400.1", "text": "me too"})
    assert not fake.said("chat.postMessage")  # just talking in the thread: Kohda stays quiet
    _event(client, {"type": "app_mention", "channel": "C0GENERAL1", "user": "U_BEN", "ts": "403.1", "thread_ts": "400.1", "text": "<@U_BOT> me too"})
    assert "Asked by Ben" in str(model.seen[-1][-1].content) and fake.said("chat.postMessage")[-1]["thread_ts"] == "400.1"
    rows = [t for t in bot.repo().threads.values() if t.thread_ts == "400.1"]
    assert sorted(t.slack_user for t in rows) == ["U_ANN", "U_BEN"] and len({t.kohda_thread_id for t in rows}) == 2


def test_it_joins_new_public_channels(slack, monkeypatch):
    client, sign_in, _, fake = slack
    _install(client, _team(client, sign_in))
    info: dict = {}
    real = FakeSlack.__call__

    def answer(request):
        if request.url.path.endswith("conversations.info"):
            return httpx.Response(200, json={"ok": True, "channel": {"id": "C0NEW", **info}})
        return real(fake, request)

    from kohda.connectors import http as apps_http

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    made = {"type": "channel_created", "channel": {"id": "C0NEW", "name": "new", "creator": "U_BEN"}}
    _event(client, made)
    assert fake.said("conversations.join") == [{"channel": "C0NEW"}]
    for no in ("is_private", "is_ext_shared", "is_member"):
        info.clear()
        info[no] = True
        _event(client, made)
    _event(client, made, team="T_ELSE")
    assert len(fake.said("conversations.join")) == 1


def test_only_owners_and_admins_connect_slack(slack):
    client, sign_in, _, _ = slack
    ws = _team(client, sign_in)
    start = lambda: client.get("/connections/slack/start", params={"workspace": ws}, follow_redirects=False).status_code  # noqa: E731
    shown = lambda: "slack" in {c["provider"] for c in client.get(f"/workspaces/{ws}/connections").json()}  # noqa: E731
    sign_in(client, BEN)
    assert start() == 403 and not shown()
    sign_in(client, ANN)
    assert start() == 302 and shown()


async def _members(repo, ws):
    return await repo.members(ws)


def test_connecting_slack_as_a_person(slack, monkeypatch):
    from kohda.cloud import connections
    from kohda.cloud.models import Tokens

    client, sign_in, _model, _fake = slack
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "Solo"}).json()["id"]
    listed = {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}
    assert listed["slack"]["available"] and listed["slack"]["label"] == "Slack"
    start = client.get("/connections/slack/start", params={"workspace": ws}, follow_redirects=False)
    q = parse_qs(urlparse(start.headers["location"]).query)
    assert start.headers["location"].startswith("https://slack.com/oauth/v2/authorize?")
    # One "Allow": the person's own access and the bot.
    assert "search:read" in q["user_scope"][0] and "app_mentions:read" in q["scope"][0]
    assert q["redirect_uri"] == ["http://testserver/auth/slack/callback"]

    bot_ = {"token": "xoxb-team", "team_id": "T_ONE", "team_name": "Acme", "bot_user_id": "U_BOT", "scopes": "chat:write"}

    async def slack_exchange(code, redirect):
        assert code == "the-code" and redirect == "http://testserver/auth/slack/callback"
        return "ann in Acme", "search:read", Tokens(access="xoxp-ann", refresh=None, expires_at=None), dict(bot_)

    monkeypatch.setattr(connections, "slack_exchange", slack_exchange)
    # Back on another address (ngrok): no session and no state cookie, only the signed state.
    kept = dict(client.cookies)
    client.cookies.clear()
    back = client.get("/auth/slack/callback", params={"code": "the-code", "state": q["state"][0]}, follow_redirects=False)
    assert back.headers["location"] == f"http://web.test/w/{ws}/settings?connected=slack&slack_bot=added"
    client.cookies.update(kept)
    assert {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}["slack"]["account"] == "ann in Acme"
    # The bot came with it: it's listed, and a DM is answered as Ann.
    assert client.get(f"/workspaces/{ws}/slack").json()["workspaces"][0]["teamName"] == "Acme"
    _model.replies.append(ai(text="Hello Ann."))
    _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": "500.1", "text": "hi"})
    assert _fake.said("chat.update")[-1]["blocks"][0]["text"]["text"] == "Hello Ann."
    # Connecting again refreshes the bot. From another Kohda workspace, the Slack stays where it is.
    def again(workspace: str) -> str:
        s = parse_qs(urlparse(client.get("/connections/slack/start", params={"workspace": workspace},
                                         follow_redirects=False).headers["location"]).query)["state"][0]
        return client.get("/auth/slack/callback", params={"code": "the-code", "state": s}, follow_redirects=False).headers["location"]

    assert again(ws).endswith("slack_bot=updated")
    other = client.post("/workspaces", json={"name": "Other"}).json()["id"]
    assert again(other).endswith("slack_bot=elsewhere")
    assert client.get(f"/workspaces/{ws}/slack").json()["workspaces"][0]["teamId"] == "T_ONE"
    # Nobody left in the workspace it was tied to: connecting is enough to bring the bot over.
    repo = client.app.state.cloud
    for key in [k for k in repo.roles if k[0] == ws]:
        del repo.roles[key]
    assert again(other).endswith("slack_bot=added")
    assert client.get(f"/workspaces/{other}/slack").json()["workspaces"][0]["teamId"] == "T_ONE"
    ws = other
    # Other apps still need the cookie set when they started.
    gh = parse_qs(urlparse(client.get("/connections/github/start", params={"workspace": ws}, follow_redirects=False)
                           .headers["location"]).query)
    client.cookies.clear()
    nope = client.get("/auth/github/callback", params={"code": "the-code", "state": gh["state"][0]}, follow_redirects=False)
    assert "connected=" not in nope.headers["location"]


def test_the_manifest_matches_the_scopes_kohda_asks_for():
    from pathlib import Path

    import yaml

    from kohda.cloud.connections import SLACK_USER_SCOPES
    from kohda.slack.install import BOT_SCOPES

    manifest = yaml.safe_load((Path(__file__).parents[2] / "docs" / "slack-app-manifest.yml").read_text())
    assert sorted(manifest["oauth_config"]["scopes"]["bot"]) == sorted(BOT_SCOPES)
    assert sorted(manifest["oauth_config"]["scopes"]["user"]) == sorted(SLACK_USER_SCOPES.split())
    assert manifest["features"]["slash_commands"][0]["url"].endswith("/slack/commands")
    assert manifest["features"]["app_home"]["home_tab_enabled"]
    assert "app_home_opened" in manifest["settings"]["event_subscriptions"]["bot_events"]


def test_a_slack_chat_about_a_project_has_the_code(slack):
    """With one project, a new Slack conversation is about it: Kohda gets the code tools and, for owners, the Coding
    desk. With several and a message about the app, it asks which, with buttons."""
    from test_projects_api import _onboard

    from kohda.projects import service as projects

    client, sign_in, model, fake = slack
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    prid = client.get(f"/workspaces/{ws}/projects/{project['id']}/profile").json()["latest"]["id"]
    assert client.post(f"/workspaces/{ws}/projects/{project['id']}/profiles/{prid}/approve").status_code == 200
    _install(client, ws)

    model.replies.append(ai(text="The task list is in src/tasks."))
    _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": "600.1",
                    "text": "where is the task list page?"})
    assert "project_search" in model.bound[-1] and "coding_start" in model.bound[-1]
    assert "This chat is about the project" in str(model.seen[-1][0].content)

    # Several projects, a message about the app that names none: which one?
    real = projects.repo().projects

    async def two(workspace_id):
        found = await real(workspace_id)
        return [*found, replace(found[0], id="prj_other", name="Billing site", repo_full_name="acme/billing")]

    import pytest as pt

    mp = pt.MonkeyPatch()
    mp.setattr(projects.repo(), "projects", two)
    try:
        fake.calls.clear()
        seen = len(model.seen)
        _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": "601.1",
                        "text": "add a dark mode button to the app"})
        card = fake.said("chat.postMessage")[-1]
        assert card["text"] == "Which project is this about?" and len(model.seen) == seen
        labels = [b["text"]["text"] for b in card["blocks"][1]["elements"]]
        assert labels == [project["name"], "Billing site", "None, just a question"]
        first = card["blocks"][1]["elements"][0]
        # A general question in the same workspace isn't asked about.
        model.replies.append(ai(text="Hello."))
        _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": "602.1", "text": "good morning"})
        assert "project_search" not in model.bound[-1]
    finally:
        mp.undo()
    # Picking the project runs the question in a chat about it.
    model.replies.append(ai(text="I'll plan it."))
    _click(client, first["action_id"], first["value"], "U_ANN")
    assert "project_search" in model.bound[-1] and "dark mode" in str(model.seen[-1][-1].content)


async def test_slack_gets_the_starts_address_when_a_person_connects(monkeypatch):
    from kohda.cloud import connections

    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
        return httpx.Response(200, json={"ok": False, "error": "bad_redirect_uri"})

    real = httpx.AsyncClient
    monkeypatch.setattr(connections.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    for given, used in (("https://a.test/auth/slack/callback", "https://a.test/auth/slack/callback"), ("", connections.slack_redirect())):
        with pytest.raises(connections.ConnectError):
            await connections.slack_exchange("c", given)
        assert sent[-1]["redirect_uri"] == used


def test_settings_pasted_with_quotes_or_spaces(monkeypatch):
    from kohda.core.config import Settings

    monkeypatch.setenv("KOHDA_SLACK_CLIENT_ID", '"12.34"')
    monkeypatch.setenv("KOHDA_SLACK_REDIRECT_URI", " https://a.test/callback\n")
    monkeypatch.setenv("KOHDA_SMTP_PORT", ' "587" ')
    s = Settings(_env_file=None)
    assert (s.slack_client_id, s.slack_redirect_uri, s.smtp_port) == ("12.34", "https://a.test/callback", 587)
