"""The chat panel inside an onboarded app, end to end: panel settings, the app's signed token → a panel session, what a
panel user may reach (and may not), app actions run in the browser (reads at once, changes after Confirm), roles,
connect links, and usage counts."""

from __future__ import annotations

import time

from fakes import ai, call
from test_projects_api import _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda.panel import tokens
from kohda.panel.service import _pattern, clean_path

ORIGIN = "https://todo.example.com"


def _ready_panel(client, model, ws: str) -> tuple[str, dict, str]:
    """Ann's onboarded, approved project with its panel on. (project id, panel settings, secret)"""
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"
    prid = client.get(f"{base}/profile").json()["latest"]["id"]
    assert client.patch(f"{base}/profiles/{prid}", json={"endpointSwitches": {"POST /api/tasks": True}}).status_code == 200
    assert client.post(f"{base}/profiles/{prid}/approve").status_code == 200
    panel = client.get(f"{base}/panel").json()
    assert panel["enabled"] is False and panel["publicId"].startswith("pnl_") and not panel["hasSecret"]
    off = client.put(f"{base}/panel", json={"enabled": True, "origins": [ORIGIN]})
    assert off.status_code == 400 and off.json()["error"]["code"] == "no_secret"
    secret = client.post(f"{base}/panel/secret").json()["secret"]
    saved = client.put(f"{base}/panel", json={"enabled": True, "origins": [ORIGIN + "/"], "apiBase": "/api", "openToUsers": True,
                                              "roles": ["agent", "viewer"],
                                              "roleSwitches": {"viewer": {"POST /api/tasks": False}}})
    assert saved.status_code == 200, saved.text
    panel = saved.json()
    assert panel["origins"] == [ORIGIN] and panel["hasSecret"] and panel["roles"] == ["agent", "viewer"]
    create = next(a for a in panel["actions"] if a["key"] == "POST /api/tasks")
    assert create["on"] and create["roles"] == {"agent": True, "viewer": False}
    assert 'data-panel="' + panel["publicId"] in panel["scriptTag"]
    return pid, panel, secret


def _token(secret: str, public_id: str, **claims) -> str:
    return tokens.sign({"sub": "u-42", "name": "Sam Doe", "email": "sam@todo.test", "role": "agent", "aud": public_id,
                        "iat": int(time.time()), "exp": int(time.time()) + 600, **claims}, secret)


def test_panel_session_actions_and_limits(cloud, monkeypatch):  # noqa: F811
    from kohda.core import config

    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")  # so Gmail can be connected
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid, panel, secret = _ready_panel(client, model, ws)
    public = panel["publicId"]
    look = client.get(f"/panel/{public}/theme", headers={"Origin": ORIGIN})  # the app's page asks, with no sign-in
    assert look.json()["light"]["accent"].startswith("#") and set(look.json()) == {"light", "dark", "welcome"} and look.json()["welcome"] is True
    assert look.headers["access-control-allow-origin"] == "*"
    assert client.get("/panel/pnl_nothing/theme").json() == {"light": {}, "dark": {}}

    bad = client.post(f"/panel/{public}/session", json={"token": _token("wrong-secret", public), "origin": ORIGIN})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "bad_token"
    elsewhere = client.post(f"/panel/{public}/session", json={"token": _token(secret, public), "origin": "https://evil.test"})
    assert elsewhere.status_code == 403
    opened = client.post(f"/panel/{public}/session", json={"token": _token(secret, public), "origin": ORIGIN})
    assert opened.status_code == 200, opened.text
    s = opened.json()
    assert s["workspace"]["id"] == ws and s["project"]["id"] == pid and s["apiBase"] == "/api" and s["user"]["role"] == "agent"
    assert s["colours"]["found"] and s["colours"]["light"] == look.json()["light"]

    hello = s["welcome"]  # someone new sees this when the chat opens by itself
    assert hello["text"].startswith("Hi Sam!") and hello["topics"][-1]["label"] == "Show me around" and len(hello["topics"]) > 1

    h = {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}
    assert client.get("/auth/me", headers=h).json()["user"]["panel"]  # not Ann, though her Kohda cookie comes along too
    client.post("/auth/sign-out")  # on another site there's no cookie: only its bearer session
    me = client.get("/auth/me", headers=h).json()
    assert me["workspaces"][0]["role"] == "panel" and me["user"]["panel"] == {"projectId": pid, "role": "agent"}
    # never the team's side: projects, members, settings, the coding desk
    assert client.get(f"/workspaces/{ws}/projects", headers=h).status_code == 404
    assert client.get(f"/workspaces/{ws}/members", headers=h).status_code == 404
    assert client.get(f"/workspaces/{ws}/projects/{pid}/coding", headers=h).status_code == 404
    assert client.get(f"/workspaces/{ws}/connections", headers=h).status_code == 200  # their own apps

    # a read runs in the browser at once (no card); the answer goes back to Claude
    model.replies += [ai(call("app_call", {"method": "GET", "path": "/api/tasks?done=false"}, "a1")),
                      ai(text="You have 1 open task: Call Sam.")]
    seen = len(model.seen)
    asked = client.post("/ask", json={"text": "What's open?", "projectId": "prj_ignored"}, headers=h)
    assert asked.status_code == 200, asked.text
    chat = asked.json()
    assert chat["project"]["id"] == pid  # a panel's chats are always about its app
    system = model.seen[seen][0].content
    assert "You are the assistant inside" in system and "<app_actions>" in system and "server/src" not in system
    assert "app_call" in model.bound[-1] and "project_search" not in model.bound[-1] and "coding_start" not in model.bound[-1]
    [pending] = chat["pending"]
    assert pending["auto"] is True and pending["browser"] == {"method": "GET", "path": "/api/tasks?done=false"}
    done = client.post(f"/threads/{chat['id']}/confirm", headers=h,
                       json={"results": {pending["id"]: {"status": 200, "body": '[{"title":"Call Sam"}]'}}})
    assert done.status_code == 200, done.text
    assert any("HTTP 200" in m.content and "Call Sam" in m.content for m in model.seen[-1] if m.type == "tool")
    assert done.json()["messages"][-1]["text"].startswith("You have 1 open task")

    # a change waits for Confirm; a blocked or unknown one never gets a card
    model.replies += [ai(call("app_call", {"method": "DELETE", "path": "/api/tasks/7"}, "a2"),
                         call("app_call", {"method": "POST", "path": "/api/tasks", "body": {"title": "Call Ann"},
                                           "summary": "Create the task Call Ann"}, "a3")),
                      ai(text="Done: Call Ann is on your list.")]
    chat = client.post("/ask", json={"text": "Add Call Ann", "threadId": chat["id"]}, headers=h).json()
    [card] = chat["pending"]
    assert card["auto"] is False and card["browser"]["body"] == {"title": "Call Ann"} and card["summary"] == "Create the task Call Ann"
    client.post(f"/threads/{chat['id']}/confirm", headers=h, json={"results": {card["id"]: {"status": 201, "body": '{"id":8}'}}})
    tools = [m.content for m in model.seen[-1] if m.type == "tool"]
    assert any("isn't one of this person's actions" in t for t in tools) and any("HTTP 201" in t for t in tools)

    # Connect buttons carry a ticket (the popup has no cookie)
    model.replies += [ai(call("connect_account", {"provider": "gmail"}, "c1")), ai(text="Tap Connect Gmail.")]
    linked = client.post("/ask", json={"text": "Connect my Gmail"}, headers=h).json()
    assert "ticket=" in str(linked) and "%2Fpanel%2Fconnected" in str(linked)
    import re as _re

    link = _re.search(r"(/connections/gmail/start\?[^'\"\s]+)", str(linked)).group(1)
    client.cookies.clear()
    went = client.get(link, follow_redirects=False)  # the popup: no cookie, the ticket says who
    assert went.status_code == 302 and "accounts.google.com" in went.headers["location"]
    assert client.get(link.replace("ticket=", "ticket=x"), follow_redirects=False).status_code == 401

    # another role: the viewer can't create tasks
    viewer = client.post(f"/panel/{public}/session", json={"token": _token(secret, public, sub="u-7", role="viewer"),
                                                          "origin": ORIGIN}).json()
    hv = {"Authorization": f"Bearer {viewer['session']}", "X-Kohda-Workspace": ws}
    model.replies += [ai(call("app_call", {"method": "POST", "path": "/api/tasks", "body": {}, "summary": "Create a task"}, "v1")),
                      ai(text="You can't add tasks.")]
    seen = len(model.seen)
    chat = client.post("/ask", json={"text": "Add a task"}, headers=hv).json()
    assert chat["pending"] == [] and '"POST"' not in model.seen[seen][0].content.split("<app_actions>")[1]

    # usage: counts only
    sign_in(client, __import__("test_projects_api").ANN)
    usage = client.get(f"/workspaces/{ws}/projects/{pid}/panel").json()["usage"]
    assert usage[0]["people"] == 2 and usage[0]["chats"] == 3 and usage[0]["messages"] == 4 and usage[0]["actions"] == 1


def test_paths_and_patterns():
    assert clean_path("/api/tasks?x=1") == "/api/tasks?x=1"
    for bad in ("api/tasks", "//evil.test/x", "/api/../admin", "https://evil.test", "/a b"):
        assert clean_path(bad) is None
    assert _pattern("/api/tasks/:id").match("/api/tasks/12") and not _pattern("/api/tasks/:id").match("/api/tasks/12/x")
    assert _pattern("/api/tasks/{task_id}/notes").match("/api/tasks/9/notes")
    assert _pattern("/app/tasks/[id]").match("/app/tasks/abc")


def test_tokens():
    good = tokens.sign({"sub": "1", "aud": "pnl_x", "exp": int(time.time()) + 300, "iat": int(time.time())}, "s")
    assert tokens.verify(good, "s", "pnl_x").external_id == "1"
    for token, why in ((good, "another panel"),
                       (tokens.sign({"sub": "1", "aud": "pnl_x", "exp": int(time.time()) - 600}, "s"), "expired"),
                       (tokens.sign({"sub": "1", "aud": "pnl_x", "iat": int(time.time()), "exp": int(time.time()) + 90000}, "s"), "too long")):
        try:
            tokens.verify(token, "s", "pnl_y" if why == "another panel" else "pnl_x")
        except tokens.BadToken as e:
            assert why.split()[0] in str(e)
        else:
            raise AssertionError(why)


def test_the_owner_can_ask_for_code_changes_from_the_app(cloud, monkeypatch):  # noqa: F811
    """Inside the app, only a workspace owner or admin (by a verified email) gets the coding desk; it runs as them."""
    from types import SimpleNamespace

    from test_projects_api import ANN

    from kohda.coding import service as desk

    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, panel, secret = _ready_panel(client, model, ws)
    public = panel["publicId"]

    def session(**claims) -> dict:
        s = client.post(f"/panel/{public}/session", json={"token": _token(secret, public, **claims), "origin": ORIGIN}).json()
        return {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}

    sam = session()  # an app user who isn't in the workspace
    ann = session(sub="u-ann", email=ANN.email.upper(), name="Ann")  # Ann owns the workspace
    client.post("/auth/sign-out")  # inside the app there's no Kohda cookie: only the panel's bearer session
    model.replies.append(ai(text="Only the app's owner can ask for that."))
    seen = len(model.seen)
    client.post("/ask", json={"text": "Make the header blue"}, headers=sam)
    system = model.seen[seen][0].content
    assert "You are the assistant inside" in system
    assert "coding_start" not in model.bound[-1] and "only its owner" in system

    started = []

    async def create(workspace_id, project, caller, user_id, title, details, base_branch=None):
        started.append((workspace_id, caller.id, caller.role, user_id, title))
        return SimpleNamespace(number=1, status="planning", base_branch="main", error=None)

    monkeypatch.setattr(desk, "create", create)
    model.replies += [ai(call("coding_start", {"title": "Make the header blue", "details": "The top bar.",
                                               "summary": "Start a coding task: make the header blue"}, "k1")),
                      ai(text="Started task #1.")]
    seen = len(model.seen)
    chat = client.post("/ask", json={"text": "Make the header blue"}, headers=ann).json()
    assert "coding_start" in model.bound[-1] and "app_call" in model.bound[-1] and "project_search" in model.bound[-1]
    assert "also owns" in model.seen[seen][0].content
    assert len(chat["pending"]) == 1
    client.post(f"/threads/{chat['id']}/confirm", headers=ann, json={})
    owner_id = started[0][1].partition(":")[2]
    assert started and started[0][0] == ws and started[0][2] == "owner" and started[0][3] == owner_id
    assert owner_id != "" and not owner_id.startswith("u-")  # Ann's Kohda account, not the app user


def test_the_owners_kohda_github_is_used_in_the_app(cloud, monkeypatch):  # noqa: F811
    """The owner connects GitHub once, in Kohda: the app's chat doesn't ask again. Without a working connection its one
    button connects their Kohda account. Someone it doesn't recognise hears why, and gets no GitHub talk."""
    import asyncio
    import re
    from urllib.parse import unquote

    from test_projects_api import ANN

    from kohda.cloud import connections
    from kohda.cloud.models import Tokens
    from kohda.cloud.tokens import read_state
    from kohda.coding import github
    from kohda.core import config

    s = config.settings()
    for name, value in (("token_key", "test-token-key"), ("github_client_id", "gh-id"), ("github_client_secret", "gh-secret")):
        monkeypatch.setattr(s, name, value)
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, panel, secret = _ready_panel(client, model, ws)
    public = panel["publicId"]
    ann_id = client.get("/auth/me").json()["user"]["id"]

    def session(**body) -> dict:
        got = client.post(f"/panel/{public}/session", json={"origin": ORIGIN, **body}).json()
        return {"Authorization": f"Bearer {got['session']}", "X-Kohda-Workspace": ws}

    ann = session(token=_token(secret, public, sub="u-ann", email=ANN.email, name="Ann"))
    sam = session(token=_token(secret, public))
    client.post("/auth/sign-out")

    def ask(headers) -> tuple[str, str, str]:
        """(the system prompt, what the tool told the model, the reply)"""
        model.replies += [ai(call("connect_account", {"provider": "github"}, "g1")), ai(text="OK.")]
        seen = len(model.seen)
        reply = client.post("/ask", json={"text": "Make the header blue"}, headers=headers).json()
        return model.seen[seen][0].content, [m.content for m in model.seen[-1] if m.type == "tool"][-1], str(reply)

    # none in Kohda yet: one button, and it is for Ann's Kohda account, not the app user
    system, told, reply = ask(ann)
    assert "isn't connected in Kohda yet" in system and "button is shown" in told
    link = re.search(r"(/connections/github/start\?[^'\"\s]+)", reply).group(1)
    ticket = re.search(r"ticket=([^&]+)", link).group(1)
    assert read_state(unquote(ticket))["u"] == ann_id
    went = client.get(link, follow_redirects=False)
    assert went.status_code == 302 and "github.com" in went.headers["location"]

    # connected in Kohda: never asked again
    asyncio.run(connections._repo.save_connection(ws, ann_id, "github", "ann-gh", "repo", Tokens("tok", None, None), "test-token-key"))

    async def fine(caller):
        assert caller.id == f"{ws}:{ann_id}"
        return True

    monkeypatch.setattr(github, "works", fine)
    system, told, reply = ask(ann)
    assert "already connected in Kohda" in system and told.startswith("Not needed") and "/connections/github/start" not in reply

    # GitHub stopped accepting it: the button is back
    async def broken(caller):
        return False

    monkeypatch.setattr(github, "works", broken)
    assert "/connections/github/start" in ask(ann)[2]

    # not recognised: told why
    model.replies.append(ai(text="Only the owner can."))
    seen = len(model.seen)
    client.post("/ask", json={"text": "Make the header blue"}, headers=sam)
    system = model.seen[seen][0].content
    assert "Never offer to connect GitHub" in system and "sam@todo.test, their sign-in here, isn't an owner's" in system


async def test_a_rate_limit_is_not_a_broken_github(monkeypatch):
    from kohda.coding import github
    from kohda.connectors.http import ToolError
    from kohda.core.caller import Caller

    for message, works in (("GitHub says too many requests right now.", True), ("GitHub no longer accepts this connection.", False)):
        async def answer(*a, message=message, **k):
            raise ToolError(message)

        monkeypatch.setattr(github, "call", answer)
        assert await github.works(Caller(id="ws:u", name="", email="", role="owner")) is works


def test_the_owner_proves_it_with_an_emailed_code(cloud, monkeypatch):  # noqa: F811
    """Clerk's token has no email: only the page says it. The owner types a code once; nobody else gets anywhere."""
    import re

    from test_projects_api import ANN

    from kohda.cloud import mail
    from kohda.panel import tokens

    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, panel, _ = _ready_panel(client, model, ws)
    public = panel["publicId"]
    monkeypatch.setattr(tokens, "verify", lambda token, *a: tokens.AppUser(token, "Ann", ANN.email if not token.startswith("u-sam") else "sam@shop.test", ""))
    out: list = []

    async def send(m):
        out.append(m)
        return True

    monkeypatch.setattr(mail, "send", send)

    def session(who: str) -> dict:
        s = client.post(f"/panel/{public}/session", json={"token": who.ljust(30, "x"), "origin": ORIGIN}).json()
        return {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}

    def ask(headers: dict, text: str, *replies, thread=None) -> dict:
        model.replies += [*replies]
        return client.post("/ask", json={"text": text, **({"threadId": thread} if thread else {})}, headers=headers).json()

    ann, other, sam = session("u-ann"), session("u-pretends"), session("u-sam")
    client.post("/auth/sign-out")

    # Someone whose email isn't an owner's: no mail goes out.
    ask(sam, "Make it blue", ai(call("confirm_owner", {}, "s1")), ai(text="Only the owner can."))
    assert not out and "isn't an owner's" in str(model.seen[-1][-1].content)

    chat = ask(ann, "Make it blue", ai(call("confirm_owner", {}, "a1")), ai(text="Type the code I emailed."))
    assert "coding_start" not in model.bound[-1] and [m.to for m in out] == [ANN.email]
    code = re.search(r": (\d{6})", out[-1].text).group(1)
    assert code not in out[-1].subject + str(model.seen[-1]) and "Kohda won't ask" not in out[-1].text + out[-1].html

    # Another app account that shows Ann's email can't use her code, or guess.
    ask(other, code, ai(call("confirm_owner", {"code": code}, "o1")), ai(text="No."))
    assert "expired" in str(model.seen[-1][-1].content) and "coding_start" not in model.bound[-1]
    wrong = "000000" if code != "000000" else "111111"
    ask(ann, wrong, ai(call("confirm_owner", {"code": wrong}, "a2")), ai(text="Not right."), thread=chat["id"])
    assert "isn't right" in str(model.seen[-1][-1].content)

    # The code: in the same answer she can already start the change.
    task = {"title": "Make it blue", "details": "The header.", "summary": "Start: make it blue"}
    done = ask(ann, code, ai(call("confirm_owner", {"code": f" {code} "}, "a3")), ai(call("coding_start", task, "a4")), thread=chat["id"])
    assert len(done["pending"]) == 1 and "coding_start" in model.bound[-1] and "also owns" in model.seen[-1][0].content

    # Remembered the next time she opens the app; the pretender still isn't.
    ask(session("u-ann"), "Hi", ai(text="Hi."))
    assert "coding_start" in model.bound[-1] and "confirm_owner" not in model.bound[-1]
    ask(session("u-pretends"), "Hi", ai(text="Hi."))
    assert "coding_start" not in model.bound[-1]
