"""An app's people in Slack: the app adds the bot, its server says who is writing, and Kohda works in the app as them."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
from fakes import ai, call
from test_app_pack import AGENT, HUB, _connect, files
from test_projects_api import ANN, _team, cloud  # noqa: F401  (the fixture)
from test_slack import _click, _event, _headers, slack  # noqa: F401  (the fixture)

from kohda.panel import remote
from kohda.slack import bot

SERVER = AGENT.replace("  prefix: /api/v1\n", "  prefix: /api/v1\n  uploads: /assistant/uploads\n  server: /kohda-connect/server\n"
                       "  forward_headers: [cookie, x-hub-channel, x-hub-slack-team]\n")


class FakeHub:
    """The Hub: its server's answers to Kohda, and its API."""

    def __init__(self):
        self.secret = ""
        self.on = {ANN.email: "admin", "eve@elsewhere.test": "agent"}  # Ben is a member of the Kohda workspace, not here
        self.down = False
        self.handed: list[tuple[str, dict]] = []  # Slack messages and clicks offered to the Hub
        self.open: set[str] = set()
        self.calls: list[tuple[str, str, dict, httpx.Headers]] = []
        self.answer: dict[str, httpx.Response] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self.down:
            raise httpx.ConnectError("down")
        if path.startswith("/api/v1/kohda-connect/server/"):
            what = path.rsplit("/", 1)[-1]
            assert request.headers["x-kohda-signature"] == remote.sign(self.secret, request.headers["x-kohda-timestamp"], what, request.content)
            body = json.loads(request.content)
            if what == "people":
                return httpx.Response(200, json={"people": [{"id": "h-" + e, "email": e, "name": e.split("@")[0].title(), "role": self.on[e]}
                                                            for e in body["emails"] if e in self.on]})
            if what == "session":
                sid = f"s{len(self.calls)}-{body['email']}"
                self.open.add(sid)
                return httpx.Response(200, json={"id": sid, "headers": {"cookie": sid, "x-hub-channel": body["channel"], "x-evil": "1"}})
            if what.startswith("slack-"):
                self.handed.append((what, body))
                return httpx.Response(200, json={"taken": what == "slack-action" or "feature:" in body["event"]["text"]})
            self.open.discard(body["id"])
            return httpx.Response(200, json={"ended": True})
        self.calls.append((request.method, request.url.raw_path.decode(), json.loads(request.content or b"{}") if request.method != "PUT" else {}, request.headers))
        if request.url.host == "hub.example.com":
            assert request.headers["cookie"] in self.open  # a live sign-in of theirs, never one left over
        key = f"{request.method} {path}"
        return self.answer.get(key) or httpx.Response(200, json={"ok": True}, headers={"set-cookie": "leak=1; Path=/"})


@pytest.fixture
def hub(slack):  # noqa: F811
    client, sign_in, model, fake = slack
    ws = _team(client, sign_in)
    app, key = _connect(client, ws)
    base = f"/apps/{app['panelId']}"
    theirs = FakeHub()
    theirs.secret = app["secret"]
    remote.use_http(remote.new_client(httpx.MockTransport(theirs)))
    remote._moved.clear()
    assert client.post(f"{base}/slack/start", json={"back": "/admin-panel/kohda"}, headers=key).json()["error"]["code"] == "app_not_ready"
    sent = client.post(f"{base}/pack", json={**files(), "agent": SERVER}, headers=key)
    assert sent.status_code == 200, sent.text
    _approve(client, base, key)
    client.post("/auth/sign-out")
    try:
        yield client, model, fake, theirs, base, key
    finally:
        remote.use_http(None)


def _approve(client, base: str, key: dict) -> None:
    look = client.get(f"{base}/actions", headers=key).json()
    assert client.put(f"{base}/actions", json={"id": look["id"], "approve": True}, headers=key).json()["approved"]


def _add(client, base: str, key: dict) -> str:
    assert client.post(f"{base}/slack/start", json={"back": "/admin-panel/kohda"}).status_code == 401
    assert client.post(f"{base}/slack/start", json={"back": "//evil.test"}, headers=key).headers.get("location") is None
    url = client.post(f"{base}/slack/start", json={"back": "/admin-panel/kohda"}, headers=key).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    back = client.get("/auth/slack/callback", params={"code": "c", "state": state}, follow_redirects=False)
    return back.headers["location"]


def _dm(client, ts: str, text: str, user: str = "U_ANN", **more) -> None:
    _event(client, {"type": "message", "channel_type": "im", "channel": "D_" + user[2:], "user": user, "ts": ts, "text": text, **more})


def _send(client, payload: dict) -> None:
    raw = urlencode({"payload": json.dumps({"team": {"id": "T_ONE"}, "user": {"id": "U_ANN"}, **payload})}).encode()
    client.post("/slack/actions", content=raw, headers={**_headers(raw), "content-type": "application/x-www-form-urlencoded"})


def _text(fake) -> str:
    return json.dumps([b for m, b, _ in fake.calls if m.startswith("chat.")])


def test_the_app_adds_the_bot_and_manages_it(hub):
    client, _, fake, _, base, key = hub
    # both of the app's people in that Slack are welcomed, the Kohda member who isn't one is not; back to the app's own page
    assert _add(client, base, key) == f"{HUB}/admin-panel/kohda?slack=connected&team=Acme&welcomed=2#slack"
    got = client.get(f"{base}/slack", headers=key).json()
    assert got["canConnect"] and got["ready"] and [(w["teamId"], w["welcomed"]) for w in got["workspaces"]] == [("T_ONE", 2)]
    assert client.get(f"{base}/slack").status_code == 401
    assert client.post(f"{base}/slack/T_OTHER/welcome", headers=key).status_code == 409
    assert client.post(f"{base}/slack/T_ONE/welcome", headers=key).json() == {"sent": 2}
    assert client.delete(f"{base}/slack/T_ONE", headers=key).json() == {"removed": True}
    assert client.get(f"{base}/slack", headers=key).json()["workspaces"] == [] and fake.said("auth.revoke")


def test_lookups_run_and_a_change_waits_for_approve(hub):
    client, model, fake, theirs, base, key = hub
    _add(client, base, key)
    fake.calls.clear()
    theirs.answer["GET /api/v1/listings"] = httpx.Response(200, json=[{"id": "l1", "address": "12 Oak St"}], headers={"set-cookie": "leak=1; Path=/"})
    model.replies += [ai(call("load_skill", {"name": "listings"}, "c1")), ai(call("app_call", {"method": "GET", "path": "/listings?mine=1"}, "c2")),
                      ai(text="One listing: 12 Oak St. [Open](/listings/l1)")]
    _dm(client, "1.1", "my listings?")
    method, path, _, headers = theirs.calls[-1]
    assert (method, path, headers["x-hub-channel"]) == ("GET", "/api/v1/listings?mine=1", "slack_dm") and "x-evil" not in headers
    assert "12 Oak St" in str(model.seen[-1][-1].content) and "This chat is in Slack" in str(model.seen[-1][0].content)
    assert f"<{HUB}/listings/l1|Open>" in _text(fake) and "web.test" not in _text(fake) and "Needs your OK" not in _text(fake)
    assert not theirs.open  # their sign-in ended with the answer

    # the same thread: a change is shown, not made, until the person approves it
    model.replies.append(ai(call("app_call", {"method": "PATCH", "path": "/listings/l1", "body": {"price": 5}, "summary": "Set 12 Oak St to $5"}, "c3")))
    _dm(client, "1.2", "make it $5", thread_ts="1.1")
    card = fake.said("chat.postMessage")[-1]
    assert "Set 12 Oak St to $5" in json.dumps(card["blocks"]) and theirs.calls[-1][0] == "GET" and not theirs.open
    thread_id = next(e["value"] for b in card["blocks"] if b["type"] == "actions" for e in b["elements"] if e["action_id"] == "kohda_confirm")
    _click(client, "kohda_confirm", thread_id, "U_EVE")
    assert theirs.calls[-1][0] == "GET"  # someone else's click
    model.replies.append(ai(text="Done, it's $5."))
    _click(client, "kohda_confirm", thread_id, "U_ANN")
    assert theirs.calls[-1][:3] == ("PATCH", "/api/v1/listings/l1", {"price": 5}) and not theirs.open
    before = len(theirs.calls)
    _click(client, "kohda_confirm", thread_id, "U_ANN")  # a second press runs nothing
    assert len(theirs.calls) == before
    done = [a for a in client.get(f"{base}/activity", headers=key).json()["actions"] if a["status"] == "done"]
    assert [(a["userEmail"], a["summary"]) for a in done] == [(ANN.email, "Set 12 Oak St to $5")]


def test_who_it_answers(hub):
    client, model, fake, theirs, base, key = hub
    _add(client, base, key)
    fake.calls.clear()
    _dm(client, "2.1", "hi", user="U_BEN")  # a member of the Kohda workspace who isn't on in the app
    assert "has no account in SpaceMatch" in _text(fake) and not model.seen
    # an agent isn't offered the staff skill, though the bot is the same
    model.replies += [ai(call("load_skill", {"name": "team"}, "c1")), ai(text="No.")]
    _dm(client, "2.2", "team?", user="U_EVE")
    assert "No such skill" in str(model.seen[-1][-1].content)
    theirs.down = True
    fake.calls.clear()
    _dm(client, "2.3", "hi")
    assert "I can't reach the Hub right now" in _text(fake)
    theirs.down = False
    fake.calls.clear()
    raw = {"type": "app_home_opened", "tab": "home", "user": "U_ANN"}
    _event(client, raw)
    home = json.dumps(fake.said("views.publish"))
    assert HUB in home and "web.test" not in home and "Coding tasks" not in home


def test_an_attached_file_goes_into_the_app(hub, monkeypatch):
    from kohda.slack.client import Slack

    client, model, fake, theirs, base, key = hub
    _add(client, base, key)

    async def download(self, file, most):
        return b"0123456789"

    monkeypatch.setattr(Slack, "download", download)
    theirs.answer["POST /api/v1/assistant/uploads"] = httpx.Response(201, json={
        "id": "abcdefghij12", "urls": ["https://store.test/0", "https://store.test/1"], "chunkSize": 6})
    theirs.answer["POST /api/v1/assistant/uploads/abcdefghij12/complete"] = httpx.Response(200, json={"id": "up:abcdefghij12"})
    model.replies += [ai(call("load_skill", {"name": "listings"}, "c1")), ai(text="What should I do with it?")]
    _dm(client, "3.1", "here", files=[{"name": "clip.mp4", "mimetype": "video/mp4", "size": 10, "url_private": "https://files.slack.com/x"}], subtype="file_share")
    import re
    given = re.search(r"up:[\w-]{10,40}", str(model.seen[-1])).group(0)
    model.replies.append(ai(call("app_call", {"method": "PATCH", "path": "/listings/l1", "body": {"clip": {"upload": given}}, "summary": "Add the clip to 12 Oak St"}, "c2")))
    _dm(client, "3.2", "add it to 12 Oak", thread_ts="3.1")
    card = fake.said("chat.postMessage")[-1]
    thread_id = next(e["value"] for b in card["blocks"] if b["type"] == "actions" for e in b["elements"])
    model.replies.append(ai(text="Added."))
    _click(client, "kohda_confirm", thread_id, "U_ANN")
    done = [(m, p, b) for m, p, b, _ in theirs.calls]
    assert done[0] == ("POST", "/api/v1/assistant/uploads", {"name": "clip.mp4", "size": 10, "mimeType": "video/mp4"})
    assert [p for m, p, _ in done if m == "PUT"] == ["/0", "/1"]
    assert done[-1] == ("PATCH", "/api/v1/listings/l1", {"clip": {"upload": "up:abcdefghij12"}})
    # a storage address gets the bytes, never the person's sign-in
    assert all("cookie" not in h for m, _, _, h in theirs.calls if m == "PUT")


async def test_no_cookie_is_ever_kept():
    client = remote.new_client(httpx.MockTransport(lambda r: httpx.Response(200, headers={"set-cookie": "a=1; Path=/"})))
    await client.get("https://hub.example.com/x")
    assert not list(client.cookies.jar)


def test_moved_conversations(hub):
    """A thread from when the bot answered another workspace isn't carried on as someone else."""
    client, model, fake, _, base, key = hub
    _add(client, base, key)
    from kohda.slack.store import new_thread
    import asyncio

    asyncio.run(bot.repo().add_thread(new_thread("T_ONE", "D_ANN", "9.1", "wsp_old", "usr_old", "U_ANN")))
    fake.calls.clear()
    _dm(client, "9.2", "go on", thread_ts="9.1")
    assert "before I moved" in _text(fake) and not model.seen


def test_the_signature_the_app_checks():
    # the same value is in the Hub's tests/kohda-connect/tokens.test.ts
    assert remote.sign("s3cret", "1000", "people", b'{"emails":[]}') == "277387b77f99d4a65f6554f2d4a55b84f95f59d634a80766b05561ba6717c5f8"


@pytest.mark.parametrize("full", [False, True])
def test_private_skills_in_a_shared_channel(hub, full):
    from test_app_pack import skill

    client, model, fake, theirs, base, key = hub
    agent = SERVER.replace("roles:\n", "slack:\n  channels: full\nroles:\n") if full else SERVER
    more = files(**{"desk.md": skill("desk", "GET /coding/tasks", "POST /coding/tasks/{id}/approve", extra="staff_only: true\nprivate: true\n")})
    sent = client.post(f"{base}/pack", json={**more, "agent": agent}, headers=key).json()
    assert any("shared Slack channels" in c for c in sent["changes"]) is full  # an admin sees it before it counts
    look = client.get(f"{base}/actions", headers=key).json()
    client.put(f"{base}/actions", json={"id": look["id"], "approve": True}, headers=key)
    _add(client, base, key)

    def mention(ts: str, text: str, user: str = "U_ANN") -> None:
        _event(client, {"type": "app_mention", "channel": "C_TEAM", "user": user, "ts": ts, "text": f"<@U_BOT> {text}"})

    model.replies.append(ai(call("load_skill", {"name": "desk"}, "c1")))
    if not full:
        model.replies.append(ai(text="Not here."))
        mention("5.1", "check the tasks")
        assert "can't be used in a shared Slack channel" in str(model.seen[-1][-1].content) and not theirs.calls
        return
    model.replies += [ai(call("app_call", {"method": "GET", "path": "/coding/tasks"}, "c2")), ai(text="Three are ready.")]
    mention("5.1", "check the tasks")
    assert theirs.calls[-1][:2] == ("GET", "/api/v1/coding/tasks") and theirs.calls[-1][3]["x-hub-channel"] == "slack_channel"
    assert "connect_account" not in model.bound[-1]  # someone else could open the link
    # still by role, and still only the person who asked approves
    model.replies += [ai(call("load_skill", {"name": "desk"}, "c3")), ai(text="No.")]
    mention("5.2", "check the tasks", user="U_EVE")
    assert "No such skill" in str(model.seen[-1][-1].content)
    model.replies += [ai(call("load_skill", {"name": "desk"}, "c4")),
                      ai(call("app_call", {"method": "POST", "path": "/coding/tasks/t1/approve", "summary": "Approve the Canva task"}, "c5"))]
    mention("5.3", "approve Canva")
    card = fake.said("chat.postMessage")[-1]
    thread_id = next(e["value"] for b in card["blocks"] if b["type"] == "actions" for e in b["elements"])
    before = len(theirs.calls)
    _click(client, "kohda_confirm", thread_id, "U_EVE")
    assert len(theirs.calls) == before
    model.replies.append(ai(text="Approved."))
    _click(client, "kohda_confirm", thread_id, "U_ANN")
    assert theirs.calls[-1][:2] == ("POST", "/api/v1/coding/tasks/t1/approve")


def test_questions_open_a_popup_and_come_back_as_one_message(hub):
    client, model, fake, _, base, key = hub
    _add(client, base, key)
    fake.calls.clear()
    model.replies.append(ai(call("ask_questions", {"questions": [{"question": "Email or text?", "options": ["Email", "Text"]},
                                                                 {"question": "What time?"}], "skip": "Use your assumptions"}, "q1"),
                            text="Two things first."))
    _dm(client, "9.1", "remind my clients")
    card = fake.said("chat.update")[-1]
    buttons = [e for b in card["blocks"] if b["type"] == "actions" for e in b["elements"]]
    assert "Use your assumptions" in [b["text"]["text"] for b in buttons]
    opener = next(b for b in buttons if b["action_id"].startswith("kohda_ask"))

    def send(payload):
        _send(client, payload)

    send({"type": "block_actions", "channel": {"id": "D_ANN"}, "trigger_id": "trg", "message": {"ts": "1", "blocks": card["blocks"]},
          "actions": [{"action_id": opener["action_id"], "value": opener["value"]}]})
    view = fake.said("views.open")[-1]["view"]
    assert [b["label"]["text"] for b in view["blocks"]] == ["Email or text?", "What time?"]
    model.replies.append(ai(text="On it."))
    send({"type": "view_submission", "view": {**view, "state": {"values": {"q0": {"text": {"value": "Text"}}, "q1": {"text": {"value": None}}}}}})
    said = str(model.seen[-1][-1].content)
    assert "Email or text?" in said and "Text" in said and "use your best assumption" in said


def test_the_app_does_its_own_work_as_the_bot(hub):
    client, model, fake, theirs, base, key = hub
    _add(client, base, key)
    _dm(client, "1.1", "feature: a filter")  # without 'handoff' nothing is offered
    assert not theirs.handed and model.seen
    sent = client.post(f"{base}/pack", json={**files(), "agent": SERVER.replace("roles:\n", "slack:\n  handoff: true\nroles:\n")}, headers=key)
    assert sent.status_code == 200
    _approve(client, base, key)
    fake.calls.clear()
    model.seen.clear()

    _dm(client, "2.1", "feature: a filter on the leads page")
    what, body = theirs.handed[-1]
    assert (what, body["team"], body["event"]["user"]) == ("slack-event", "T_ONE", "U_ANN") and not model.seen and not fake.said("chat.postMessage")
    # a reply in the Hub's own thread goes there; one in a thread nobody knows stays unanswered
    _dm(client, "2.2", "feature: and by agent", thread_ts="2.1")
    assert theirs.handed[-1][1]["event"]["thread_ts"] == "2.1"
    _dm(client, "2.3", "thanks", thread_ts="0.5")
    assert theirs.handed[-1][1]["event"]["thread_ts"] == "0.5" and not model.seen and not fake.said("chat.postMessage")
    # not the Hub's: Kohda answers, and its own conversation is never offered again
    model.replies += [ai(text="Hello."), ai(text="Sure.")]
    _dm(client, "3.1", "hi")
    n = len(theirs.handed)
    _dm(client, "3.2", "feature: more", thread_ts="3.1")
    assert len(model.seen) == 2 and len(theirs.handed) == n
    _dm(client, "4.1", "feature: x", user="U_BEN")  # not on in the app: never offered
    assert len(theirs.handed) == n

    # its buttons, and a popup whose answers go over with their questions
    _click(client, "coding_build", "row1", "U_ANN")
    what, body = theirs.handed[-1]
    assert what == "slack-action" and body["payload"]["actions"] == [{"action_id": "coding_build", "value": "row1"}] and body["payload"]["user"] == {"id": "U_ANN"}
    n = len(theirs.handed)

    def ask(value: dict, *typed: str | None) -> dict:
        _send(client, {"type": "block_actions", "channel": {"id": "D_ANN"}, "trigger_id": "trg", "message": {"ts": "200.1", "thread_ts": "2.1"},
                       "actions": [{"action_id": "coding_ask_x", "value": json.dumps(value)}]})
        view = fake.said("views.open")[-1]["view"]
        assert [b["label"]["text"] for b in view["blocks"]] == value["q"]
        _send(client, {"type": "view_submission", "view": {**view, "state": {"values": {f"q{i}": {"text": {"value": t}} for i, t in enumerate(typed)}}}})
        return theirs.handed[-1][1]["payload"]["actions"][0]

    ask({"t": "row1", "q": ["Email or text?", "What time?"]}, None, None)
    assert len(theirs.handed) == n  # nothing written, nothing sent
    got = ask({"t": "row1", "q": ["Email or text?", "What time?"]}, "Text", None)
    assert got["action_id"] == "coding_answers"
    assert json.loads(got["value"]) == {"t": "row1", "said": "- Email or text?\n  Answer: Text\n- What time?\n  Answer: Your choice: use your assumption."}
    assert json.loads(ask({"t": "row1", "l": "Change the plan", "q": ["What should change?"]}, "Smaller")["value"])["said"] == "Smaller"


def test_the_app_writes_as_the_bot(hub, monkeypatch):
    from kohda.slack.client import Slack

    client, _, fake, _, base, key = hub
    _add(client, base, key)
    fake.calls.clear()
    say = {"method": "chat.postMessage", "body": {"channel": "D_ANN", "text": "Good morning"}}
    assert client.post(f"{base}/slack/T_ONE/call", json=say, headers=key).json()["ok"]
    assert fake.calls[-1] == ("chat.postMessage", say["body"], "Bearer xoxb-team")
    found = client.post(f"{base}/slack/T_ONE/call", json={"method": "users.info", "body": {"user": "U_ANN"}, "form": True}, headers=key).json()
    assert found["user"]["profile"]["email"] == ANN.email
    fake.refuse.add("chat.update")  # Slack's own refusal comes back as it is
    assert client.post(f"{base}/slack/T_ONE/call", json={"method": "chat.update"}, headers=key).json() == {"ok": False, "error": "refused"}
    n = len(fake.calls)
    assert client.post(f"{base}/slack/T_ONE/call", json=say).status_code == 401
    assert client.post(f"{base}/slack/T_OTHER/call", json=say, headers=key).status_code == 409
    assert client.post(f"{base}/slack/T_ONE/call", json={"method": "auth.revoke"}, headers=key).status_code == 422
    assert client.post(f"{base}/slack/T_ONE/file", json={"url": "https://evil.test/x"}, headers=key).status_code == 422
    assert len(fake.calls) == n

    async def download(self, file, most):
        return b"png" if file["url_private"].endswith("/a") else None

    monkeypatch.setattr(Slack, "download", download)
    assert client.post(f"{base}/slack/T_ONE/file", json={"url": "https://files.slack.com/a"}, headers=key).content == b"png"
    assert client.post(f"{base}/slack/T_ONE/file", json={"url": "https://files.slack.com/b"}, headers=key).status_code == 409


SAM = {"id": "h-eve", "email": "eve@elsewhere.test", "name": "Eve", "role": "agent"}


def _own_slack(monkeypatch, team: str = "T_ONE", slack_user: str = "U_OTHER"):
    from kohda.cloud import connections
    from kohda.cloud.models import Tokens

    async def slack_person(code, redirect):
        assert code == "own-code" and redirect
        return f"{slack_user} in {team}", "search:read", Tokens(access="xoxp-own", refresh=None, expires_at=None), team, slack_user

    monkeypatch.setattr(connections, "slack_person", slack_person)


def test_a_person_connects_their_own_slack_from_the_app(hub, monkeypatch):
    from kohda.cloud import tokens

    client, model, fake, theirs, base, key = hub
    own = f"{base}/slack/person"
    start = {**SAM, "back": "/settings?app=slack"}
    assert client.post(f"{own}/status", json=SAM).status_code == 401
    assert client.post(f"{own}/status", json=SAM, headers=key).json() == {"available": True, "workspaces": [], "connection": None}
    assert client.post(f"{own}/start", json=start, headers=key).json()["error"]["code"] == "no_slack_workspace"  # no admin added one
    _add(client, base, key)
    assert client.post(f"{own}/start", json={**start, "back": "//evil.test"}, headers=key).status_code >= 400

    def begin() -> dict:
        return parse_qs(urlparse(client.post(f"{own}/start", json=start, headers=key).json()["url"]).query)

    def back(state: str, **params) -> str:
        return client.get("/auth/slack/callback", params={"state": state, **params}, follow_redirects=False).headers["location"]

    q = begin()
    assert q["team"] == ["T_ONE"] and "scope" not in q and "search:read" in q["user_scope"][0]  # their own access, never the bot
    page = f"{HUB}/settings?app=slack&slack="
    assert back(q["state"][0], error="access_denied") == page + "cancelled"

    _own_slack(monkeypatch, team="T_ELSE")  # another Slack workspace: refused, and that access is given back
    assert back(q["state"][0], code="own-code") == page + "other-team"
    assert ("auth.revoke", "Bearer xoxp-own") in [(m, a) for m, _, a in fake.calls]
    assert client.post(f"{own}/status", json=SAM, headers=key).json()["connection"] is None

    _own_slack(monkeypatch)
    assert back(begin()["state"][0], code="own-code") == page + "connected"
    got = client.post(f"{own}/status", json=SAM, headers=key).json()
    assert got["workspaces"] == ["Acme"] and got["connection"]["account"] == "U_OTHER in T_ONE" and not got["connection"]["reconnect"]
    other = {"id": "h-ann", "email": ANN.email, "name": "Ann", "role": "admin"}
    assert client.post(f"{own}/status", json=other, headers=key).json()["connection"] is None  # each person's own

    # The bot knows them by that account, though its email is nobody's in the app. So does the app's server.
    fake.people["U_OTHER"] = "private@mail.test"
    model.replies.append(ai(text="Hello Eve."))
    _dm(client, "9.1", "hi", user="U_OTHER")
    assert "Hello Eve." in _text(fake)
    say = lambda method, body: client.post(f"{base}/slack/T_ONE/call", json={"method": method, "body": body, "form": True}, headers=key).json()  # noqa: E731
    assert say("users.info", {"user": "U_OTHER"})["user"]["profile"]["email"] == SAM["email"]
    assert say("users.lookupByEmail", {"email": SAM["email"]})["user"]["id"] == "U_OTHER"

    assert client.post(f"{own}/disconnect", json=SAM, headers=key).json()["connection"] is None
    fake.calls.clear()
    _dm(client, "9.2", "hi again", user="U_OTHER")
    assert "I can't answer you yet" in _text(fake)

    state = begin()["state"][0]  # too late: still back to the app, never to Kohda's own site
    real = tokens.time.time
    monkeypatch.setattr(tokens.time, "time", lambda: real() + 3000)
    assert back(state, code="own-code") == page + "expired"


def test_the_apps_server_shares_a_persons_lob_keys(hub, monkeypatch):
    from kohda.cloud import connections

    client, model, fake, theirs, base, key = hub
    who = {**SAM, "id": "h-" + SAM["email"]}  # as the app names them in Slack

    async def verify(app, pasted):
        return ""

    monkeypatch.setattr(connections, "verify_key", verify)
    url, keys = f"{base}/keys/lob", {"key": "test_abcdefgh1234", "second": "live_abcdefgh9876"}
    assert client.post(f"{url}/connect", json={**who, **keys}).status_code == 401
    assert client.post(f"{base}/keys/gmail/connect", json={**who, **keys}, headers=key).status_code == 404
    assert client.post(f"{url}/connect", json={**who, "key": "nonsense-key"}, headers=key).status_code == 400
    assert client.post(f"{url}/connect", json={**who, **keys}, headers=key).json() == {"account": "Live key ending 9876"}

    _add(client, base, key)  # they have the tools at once, in Slack too; nobody else does
    fake.people["U_EVE"] = who["email"]
    model.replies.append(ai(text="Sure."))
    _dm(client, "8.1", "hi", user="U_EVE")
    assert "lob_mail" in model.bound[-1]
    model.replies.append(ai(text="Sure."))
    _dm(client, "8.2", "hi")
    assert "lob_mail" not in model.bound[-1]

    assert client.post(f"{url}/disconnect", json=who, headers=key).json() == {"removed": True}
    assert client.post(f"{url}/disconnect", json=who, headers=key).json() == {"removed": False}
