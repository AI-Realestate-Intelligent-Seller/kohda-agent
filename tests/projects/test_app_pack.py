"""An app that describes itself, end to end: approve, swap the code, send the pack, review, refresh. No repository."""

from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fakes import ai, call
from test_panel import _token
from test_projects_api import ANN, BEN, _team, cloud  # noqa: F401  (the fixture)

from kohda.projects import app_pack

HUB = "https://hub.example.com"
BACK = f"{HUB}/api/v1/kohda-connect/callback"
VERIFIER = "v" * 43
AGENT = """---
name: Kohda
app: the Hub
timezone: America/Chicago
api:
  prefix: /api/v1
roles:
  staff: [admin, ops]
  admin: [admin]
blocked:
  - ^/auth(/|$)
  - DELETE ^/users/[^/]+$
instant:
  - POST ^/documents/(pdf|docx)$
---
You are Kohda, the assistant inside the Hub.

# Answering
- Be short.
"""


def skill(name: str, *endpoints: str, extra: str = "") -> str:
    listed = "".join(f"  - {e}\n" for e in endpoints)
    return f"---\nname: {name}\ntitle: {name.title()}\ndescription: About {name}\n{extra}endpoints:\n{listed}---\nHow {name} works.\n"


def files(**more: str) -> dict:
    return {"agent": AGENT, "skills": {
        "listings.md": skill("listings", "GET /listings", "PATCH /listings/{id}", "DELETE /listings/{id}"),
        "team.md": skill("team", "GET /users", "GET /listings", "DELETE /users/{id}", extra="staff_only: true\n"), **more}}


def _approve(client, ws: str, **changes):
    body = {"name": "SpaceMatch", "appUrl": HUB + "/", "callback": BACK, "state": "state-123",
            "challenge": hashlib.sha256(VERIFIER.encode()).hexdigest(), **changes}
    return client.post(f"/workspaces/{ws}/apps/connect", json=body)


def _code(answer) -> str:
    assert answer.status_code == 200, answer.text
    url = urlparse(answer.json()["redirect"])
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == BACK and query["state"] == ["state-123"]
    return query["code"][0]


def _connect(client, ws: str) -> tuple[dict, dict]:
    got = client.post("/apps/token", json={"code": _code(_approve(client, ws)), "verifier": VERIFIER})
    assert got.status_code == 200, got.text
    return got.json(), {"Authorization": f"Bearer {got.json()['secret']}"}


def test_connect_review_and_refresh(cloud):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    app, key = _connect(client, ws)
    base, project = f"/apps/{app['panelId']}", f"/workspaces/{ws}/projects/{app['projectId']}"
    assert client.get(base, headers=key).json()["status"] == "onboarding"

    sent = client.post(f"{base}/pack", json=files(), headers=key)
    assert sent.status_code == 200 and sent.json()["status"] == "review", sent.text
    view = client.get(project).json()
    assert view["kind"] == "app" and view["appUrl"] == HUB and view["repo"] == "" and view["status"] == "draft"
    latest = client.get(f"{project}/profile").json()["latest"]
    assert latest["switches"] == {"GET /listings": True, "PATCH /listings/{id}": True, "DELETE /listings/{id}": False,
                                  "GET /users": True, "DELETE /users/{id}": False}
    roles = {f"{e['method']} {e['path']}": (e["roles"], e["blocked"]) for e in latest["profile"]["endpoints"]}
    assert roles["GET /listings"] == ([], False)  # a skill everyone has lists it too
    assert roles["GET /users"] == (["admin", "ops"], False) and roles["DELETE /users/{id}"][1]
    prid = latest["id"]
    assert client.patch(f"{project}/profiles/{prid}", json={"skills": []}).json()["error"]["code"] == "app_owns_skills"
    assert client.patch(f"{project}/profiles/{prid}", json={"endpointSwitches": {"PATCH /listings/{id}": False}}).status_code == 200
    assert client.post(f"{project}/profiles/{prid}/approve").json()["status"] == "ready"
    panel = client.get(f"{project}/panel").json()
    assert panel["enabled"] and panel["origins"] == [HUB] and panel["apiBase"] == "/api/v1"

    # the same files: nothing new. New words: used at once, and the owner's switch stays
    assert client.post(f"{base}/pack", json=files(), headers=key).json()["unchanged"]
    words = files()
    words["skills"]["listings.md"] += "More about listings.\n"
    assert client.post(f"{base}/pack", json=words, headers=key).json()["status"] == "ready"
    now = client.get(f"{project}/profile").json()
    assert now["latest"]["id"] != prid and now["approved"]["id"] == now["latest"]["id"]
    assert now["latest"]["switches"]["PATCH /listings/{id}"] is False

    # a new action waits for the owner; the approved files stay in use
    more = client.post(f"{base}/pack", json=files(**{"mail.md": skill("mail", "POST /mailers")}), headers=key).json()
    assert more["status"] == "review" and "POST /mailers" in more["changes"][0]
    assert client.get(project).json()["status"] == "review"
    assert client.get(base, headers=key).json()["skills"] == 2

    # nothing about a repository works here, and nothing breaks
    for answer in (client.post(f"{project}/runs", json={}), client.post(f"{project}/linked", json={"repo": "acme/todo"}),
                   client.get(f"{project}/linked/suggestions"), client.post(f"{project}/coding", json={"title": "Change it", "details": ""})):
        assert answer.status_code == 409 and answer.json()["error"]["code"] == "no_repo", answer.text

    # the app's own signed token opens the chat; connecting again keeps the project and ends the old secret
    ask = {"token": _token(app["secret"], app["panelId"]), "origin": HUB}
    assert client.post(f"/panel/{app['panelId']}/session", json=ask).status_code == 200
    again, _ = _connect(client, ws)
    assert (again["projectId"], again["panelId"]) == (app["projectId"], app["panelId"])
    assert client.get(base, headers=key).status_code == 401
    assert client.post(f"/panel/{app['panelId']}/session", json=ask).status_code == 401


def test_who_may_connect_and_where_the_code_goes(cloud):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    for bad in ({"callback": "https://evil.test/cb"}, {"callback": f"{HUB}.evil.test/cb"}, {"callback": f"{BACK}?x=1"},
                {"appUrl": "http://hub.example.com", "callback": "http://hub.example.com/cb"}, {"appUrl": "https://a@hub.example.com"}):
        assert _approve(client, ws, **bad).status_code == 400, bad
    assert _approve(client, ws, appUrl="http://localhost:5173", callback="http://localhost:5173/cb").status_code == 200

    code = _code(_approve(client, ws))
    assert client.post("/apps/token", json={"code": code, "verifier": "w" * 43}).status_code == 400
    assert client.post("/apps/token", json={"code": code, "verifier": VERIFIER}).status_code == 400  # one try only
    app, key = _connect(client, ws)
    assert client.get(f"/apps/{app['panelId']}").status_code == 401
    assert client.get(f"/apps/{app['panelId']}", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/apps/pnl_nothing", headers=key).status_code == 401
    sign_in(client, BEN)
    assert _approve(client, ws).status_code == 403


def _pack(**changes) -> app_pack.Pack:
    return app_pack.Pack(**{**files(), **changes})


@pytest.mark.parametrize(("changes", "says"), [
    ({"skills": {}}, "no skill files"),
    ({"agent": AGENT.replace("  prefix: /api/v1\n", "  other: x\n")}, "prefix"),
    ({"agent": AGENT.replace("^/auth(/|$)", "^/(a+)+$")}, "too complicated"),
    ({"agent": AGENT.replace("^/auth(/|$)", "^/auth(")}, "couldn't be read"),
    ({"agent": "no front matter here"}, "couldn't be read"),
    ({"skills": {"a.md": skill("a", "FETCH /x")}}, "bad endpoint"),
    ({"skills": {"a.md": skill("a", "GET /x"), "b.md": skill("a", "GET /y")}}, "Two skills"),
    ({"skills": {"a.md": skill("a", "GET /x") + 'api_key = "abcdefgh12345"\n'}}, "password or key"),
])
def test_broken_packs_say_what_is_wrong(changes, says):
    with pytest.raises(app_pack.PackError, match=says):
        app_pack.profile_of(_pack(**changes), "Hub")


def test_what_needs_another_look():
    old = app_pack.profile_of(_pack(), "Hub")

    def seen(agent: str = AGENT, **skills: str) -> str:
        return " ".join(app_pack.widened(old, app_pack.profile_of(_pack(agent=agent, skills={**files()["skills"], **skills}), "Hub")))

    assert seen() == "" and seen(AGENT.replace("Be short.", "Be kind.")) == ""
    assert seen(**{"team.md": skill("team", "GET /users", extra="staff_only: true\n")}) == ""  # less than before
    assert "GET /users" in seen(**{"team.md": skill("team", "GET /users")})  # was the staff's
    assert "No longer blocked" in seen(AGENT.replace("  - ^/auth(/|$)\n", ""))
    assert "without Confirm" in seen(AGENT.replace("(pdf|docx)$", "(pdf|docx)$\n  - PATCH ^/listings/"))
    assert "staff or admin" in seen(AGENT.replace("[admin, ops]", "[admin, ops, agent]"))
    assert "moved" in seen(AGENT.replace("/api/v1", "/api/v2"))


def test_the_spacematch_files_are_a_valid_pack():
    folder = Path(__file__).parents[2] / "agents" / "spacematch"
    pack = app_pack.Pack(agent=(folder / "AGENT.md").read_text(), theme=(folder / "THEME.md").read_text(),
                         skills={f.name: f.read_text() for f in (folder / "skills").glob("*.md")})
    profile = app_pack.profile_of(pack, "SpaceMatch")
    assert len(profile.skills) == len(pack.skills) and len(profile.endpoints) > 200
    assert not [e.key for e in profile.endpoints if e.blocked] and profile.colours.found


def _chat(client, sign_in, *, role: str = "agent", pack: dict | None = None, switches: dict | None = None) -> dict:
    """An approved app with its chat open for one person: the headers of their panel session."""
    ws = _team(client, sign_in)
    app, key = _connect(client, ws)
    client.post(f"/apps/{app['panelId']}/pack", json=pack or files(), headers=key)
    project = f"/workspaces/{ws}/projects/{app['projectId']}"
    prid = client.get(f"{project}/profile").json()["latest"]["id"]
    if switches:
        client.patch(f"{project}/profiles/{prid}", json={"endpointSwitches": switches})
    assert client.post(f"{project}/profiles/{prid}/approve").status_code == 200
    s = client.post(f"/panel/{app['panelId']}/session", json={"token": _token(app["secret"], app["panelId"], role=role), "origin": HUB}).json()
    client.post("/auth/sign-out")
    return {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}


def _told(model) -> list[str]:
    return [m.content for m in model.seen[-1] if m.type == "tool"]


def test_the_chat_works_from_the_apps_skills(cloud):  # noqa: F811
    client, sign_in, model = cloud
    pack = files(**{"documents.md": skill("documents", "POST /documents/pdf")})
    h = _chat(client, sign_in, pack=pack)
    seen = len(model.seen)
    model.replies += [ai(call("app_call", {"method": "GET", "path": "/listings"}, "a0")),  # no skill loaded yet
                      ai(call("load_skill", {"name": "listings"}, "s1"), call("load_skill", {"name": "team"}, "s2")),
                      ai(call("app_call", {"method": "GET", "path": "/api/v1/listings?mine=1"}, "a1"))]
    chat = client.post("/ask", json={"text": "What are my listings?"}, headers=h).json()
    system, asked = model.seen[seen][0].content, model.seen[seen][-1].content[0]["text"]
    assert "You are the assistant inside the Hub" in system and "- Be short." in system and "- listings: About listings" in system
    assert "- team:" not in system and "<app_actions>" not in system and system.rstrip().split("# This person")[1].strip().startswith("Sam Doe, role agent")
    assert "Chicago time" in asked  # the app's own time zone
    assert {"load_skill", "app_call"} <= set(model.bound[-1]) and "project_search" not in model.bound[-1]
    told = _told(model)
    assert "Load the skill first: listings" in told[0] and "How listings works." in told[1] and "No such skill" in told[2]
    [read] = chat["pending"]
    assert read["auto"] and read["browser"] == {"method": "GET", "path": "/listings?mine=1"}  # the panel adds /api/v1 itself

    # the answer comes back without secrets; the app's pages open in the app
    model.replies += [
        ai(call("show_buttons", {"buttons": [{"label": "My listings", "open": "/listings"}]}, "b1"), text="You have one: 12 Oak St.")]
    done = client.post(f"/threads/{chat['id']}/confirm", headers=h,
                       json={"results": {read["id"]: {"status": 200, "body": '[{"address":"12 Oak St","portalToken":"abc123"}]'}}}).json()
    state = [m for m in model.seen[-1] if m.type == "tool"][-1].content
    assert "12 Oak St" in state and "abc123" not in state
    last = done["messages"][-1]
    assert "Checked Listings" in last["steps"] and last["buttons"] == [{"label": "My listings", "kind": "open", "value": f"{HUB}/listings"}]

    # the skill stays loaded; a change waits for Confirm, a harmless one (AGENT.md 'instant') runs without a card
    model.replies.append(ai(call("app_call", {"method": "PATCH", "path": "/listings/7", "body": {"requestId": "$new_uuid", "note": "x"},
                                              "summary": "Add a note to 12 Oak St"}, "a2")))
    chat = client.post("/ask", json={"text": "Note x", "threadId": chat["id"]}, headers=h).json()
    [card] = chat["pending"]
    assert not card["auto"] and card["label"] == "Listings" and card["fields"] == [["Note", "x"]]
    assert len(card["browser"]["body"]["requestId"]) == 36
    model.replies.append(ai(text="Done."))
    after = client.post(f"/threads/{chat['id']}/confirm", headers=h, json={"results": {card["id"]: {"status": 200, "body": "{}"}}}).json()
    assert "✓ Add a note to 12 Oak St" in after["messages"][-1]["steps"]
    model.replies += [ai(call("load_skill", {"name": "documents"}, "s3")),
                      ai(call("app_call", {"method": "POST", "path": "/documents/pdf", "body": {"title": "x"}, "summary": "Make the PDF"}, "a3"))]
    [instant] = client.post("/ask", json={"text": "Make it a PDF", "threadId": chat["id"]}, headers=h).json()["pending"]
    assert instant["auto"] is True


def test_switches_blocks_and_roles_hold_in_the_chat(cloud):  # noqa: F811
    client, sign_in, model = cloud
    pack = files(**{"listings.md": skill("listings", "GET /listings", "GET /listings/{id}", "GET /listings/archived", "DELETE /listings/{id}")})
    h = _chat(client, sign_in, role="ops", pack=pack, switches={"GET /listings/archived": False})
    calls = [("GET", "/listings/archived"), ("DELETE", "/listings/7"), ("DELETE", "/users/7"), ("GET", "/auth/session"), ("GET", "/listings/a%2fb"), ("GET", "/users")]
    model.replies += [ai(call("load_skill", {"name": "listings"}, "s1"), call("load_skill", {"name": "team"}, "s2")),  # ops is staff here
                      ai(*(call("app_call", {"method": m, "path": p, "summary": "Do this thing"}, f"c{i}") for i, (m, p) in enumerate(calls)))]
    chat = client.post("/ask", json={"text": "Try things"}, headers=h).json()
    assert [p["browser"]["path"] for p in chat["pending"]] == ["/users"]  # the rest never reach the page
    model.replies.append(ai(text="Done."))
    client.post(f"/threads/{chat['id']}/confirm", headers=h, json={"results": {chat["pending"][0]["id"]: {"status": 200, "body": "[]"}}})
    told = _told(model)[2:]
    assert "switched off" in told[0] and "switched off" in told[1] and "not available" in told[2] and "not available" in told[3] and "must be on the app" in told[4]


def test_the_apps_admins_see_only_their_own_peoples_activity(cloud):  # noqa: F811
    client, sign_in, model = cloud
    h = _chat(client, sign_in)
    ws = h["X-Kohda-Workspace"]
    model.replies += [ai(call("load_skill", {"name": "listings"}, "s1")),
                      ai(call("app_call", {"method": "GET", "path": "/listings"}, "a1")),
                      ai(call("app_call", {"method": "PATCH", "path": "/listings/7", "body": {"note": "x"}, "summary": "Add a note to 12 Oak St"}, "a2")),
                      ai(text="Done.")]
    chat = client.post("/ask", json={"text": "Note x"}, headers=h).json()
    for _ in range(2):  # the read, then the change
        chat = client.post(f"/threads/{chat['id']}/confirm", headers=h,
                           json={"results": {chat["pending"][0]["id"]: {"status": 200, "body": "{}"}}}).json()
    store = client.app.state.admin.store
    done = store.actions[-1]
    mine = {**done, "id": "mail", "path": "kohda:connector", "skill": "Send an email", "summary": "Tell Ann the secret", "body": {"tool": "gmail_send", "args": {"body": "secret"}}, "result": "secret"}
    store.actions += [mine, {**done, "id": "other", "user_id": f"{ws}:usr_someone_else"}]

    sign_in(client, ANN)
    app, key = _connect(client, ws)  # connecting again: a new secret, the same project
    url = f"/apps/{app['panelId']}/activity"
    assert client.get(url).status_code == 401 and client.get(url, headers={"Authorization": "Bearer kps_wrong"}).status_code == 401
    got = client.get(url, headers=key)
    assert got.status_code == 200 and "secret" not in got.text, got.text
    rows = {a["id"]: a for a in got.json()["actions"]}
    assert set(rows) == {done["id"], "mail"}  # not the read, not someone else's
    assert rows[done["id"]]["summary"] == "Add a note to 12 Oak St" and rows[done["id"]]["fields"] == [["Note", "x"]] and rows[done["id"]]["status"] == "done"
    assert rows["mail"]["summary"] == "Send an email" and not rows["mail"]["inApp"]
    usage = got.json()["usage"]
    assert usage["totals"]["questions"] == 1 and usage["totals"]["actionsRun"] == 2 and len(usage["people"]) == 1


def test_the_app_connects_and_is_managed_without_opening_kohda(cloud, monkeypatch):  # noqa: F811
    from kohda.core import config

    client, sign_in, _ = cloud
    setup, body = {"Authorization": "Bearer " + "k" * 40}, {"name": "SpaceMatch", "appUrl": HUB, "adminEmail": "ANN@example.test", "adminName": "Ann"}
    assert client.post("/apps/connect", json=body, headers=setup).json()["error"]["code"] == "not_set_up"  # off by default
    monkeypatch.setattr(config.settings(), "app_connect_key", "k" * 40)
    assert client.post("/apps/connect", json=body).status_code == 401
    assert client.post("/apps/connect", json=body, headers={"Authorization": "Bearer wrong"}).status_code == 401
    first = client.post("/apps/connect", json=body, headers=setup).json()
    ws = first["workspaceId"]

    # connecting again goes back to it, with a new secret; another address or an unknown panel gets its own workspace
    app = client.post("/apps/connect", json={**body, "adminEmail": BEN.email, "panelId": first["panelId"]}, headers=setup).json()
    assert (app["panelId"], app["workspaceId"]) == (first["panelId"], ws) and app["secret"] != first["secret"]
    for other in ({"appUrl": "https://other.example.com", "panelId": first["panelId"]}, {"panelId": "pnl_gone"}, {}):
        assert client.post("/apps/connect", json={**body, "adminEmail": "else@example.test", **other}, headers=setup).json()["workspaceId"] != ws
    sign_in(client, ANN)  # the admin's own Kohda account, if they ever use one, has the workspace
    assert [(w["id"], w["role"]) for w in client.get("/workspaces").json()] == [(ws, "owner")]
    client.put(f"/workspaces/{ws}/settings", json={"messagesPerDay": 50, "webFetch": False})
    client.post("/auth/sign-out")
    key, base = {"Authorization": f"Bearer {app['secret']}"}, f"/apps/{app['panelId']}"
    for path in ("actions", "settings"):
        assert client.get(f"{base}/{path}").status_code == 401 and client.get(f"{base}/{path}", headers=setup).status_code == 401
    assert client.get(f"{base}/actions", headers=key).json()["id"] is None

    # the first look: switch one off, allow deletes, approve
    client.post(f"{base}/pack", json=files(), headers=key)
    look = client.get(f"{base}/actions", headers=key).json()
    assert look["first"] and not look["approved"] and {a["key"]: a["on"] for a in look["actions"]}["DELETE /listings/{id}"] is False
    assert client.put(f"{base}/actions", json={"id": look["id"], "switches": {"DELETE /users/{id}": True}}, headers=key).json()["error"]["code"] == "blocked"
    done = client.put(f"{base}/actions", json={"id": look["id"], "switches": {"GET /users": False}, "allowDeletes": True, "approve": True}, headers=key).json()
    on = {a["key"]: a["on"] for a in done["actions"]}
    assert done["approved"] and on["GET /users"] is False and on["DELETE /listings/{id}"] is True and on["DELETE /users/{id}"] is False
    again = client.get(f"{base}/actions", headers=key).json()
    assert {x["key"]: x["on"] for x in again["actions"]} == on and again["allowDeletes"] is True
    assert client.get(base, headers=key).json()["status"] == "ready"

    # new files that allow more wait for a look, with the reason; the old look can't approve them
    client.post(f"{base}/pack", json=files(**{"mail.md": skill("mail", "POST /mail")}), headers=key)
    more = client.get(f"{base}/actions", headers=key).json()
    assert not more["approved"] and not more["first"] and more["changes"] == ["1 new action: POST /mail"]
    assert client.put(f"{base}/actions", json={"id": look["id"], "approve": True}, headers=key).json()["error"]["code"] == "not_latest"
    assert {a["key"]: a["on"] for a in more["actions"]}["GET /users"] is False  # the switches stay

    # its own settings: only for its chat, and never looser than the workspace's
    sent = {"messagesPerDay": 80, "messagesPerChat": 5, "webFetch": True, "voice": False}
    got = client.put(f"{base}/settings", json=sent, headers=key).json()
    assert got["settings"]["messagesPerDay"] == 80 and got["workspace"]["messagesPerDay"] == 50 and got["workspace"]["voice"] is True
    s = client.post(f"/panel/{app['panelId']}/session", json={"token": _token(app["secret"], app["panelId"], role="agent"), "origin": HUB}).json()
    h = {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}
    assert client.get("/status", headers=h).json()["dailyLimit"] == 50
    assert client.get("/voice", headers=h).json() == {"transcribe": False, "speak": False, "off": True}
    sign_in(client, ANN)
    client.put(f"/workspaces/{ws}/settings", json={"messagesPerDay": None})  # saving the workspace's keeps the app's
    assert "apps" not in client.get(f"/workspaces/{ws}/settings").json()
    assert client.get("/status", headers={"X-Kohda-Workspace": ws}).json()["dailyLimit"] == 0
    client.post("/auth/sign-out")
    assert client.get("/status", headers=h).json()["dailyLimit"] == 80


def test_the_chat_opens_on_every_address_the_app_names(cloud, monkeypatch):  # noqa: F811
    from kohda.core import config

    client = cloud[0]
    monkeypatch.setattr(config.settings(), "app_connect_key", "k" * 40)
    app = client.post("/apps/connect", json={"name": "Hub", "appUrl": HUB, "adminEmail": ANN.email},
                      headers={"Authorization": f"Bearer {'k' * 40}"}).json()
    key, local = {"Authorization": f"Bearer {app['secret']}"}, "http://localhost:5173"

    def opened(origin: str) -> int:
        token = _token(app["secret"], app["panelId"])
        return client.post(f"/panel/{app['panelId']}/session", json={"token": token, "origin": origin}).status_code

    assert opened(local) == 403
    url, body = f"/apps/{app['panelId']}/addresses", {"addresses": [f"{local}/", "http://evil.example.com", "http://[::1]:5174", "nonsense"]}
    assert client.put(url, json=body).status_code == 401 and opened(local) == 403
    assert client.put(url, json=body, headers=key).json() == {"addresses": sorted([HUB, local])}
    assert opened(local) != 403 and opened(HUB) != 403 and opened("https://other.example.com") == 403
    assert client.put(url, json={"addresses": []}, headers=key).json() == {"addresses": sorted([HUB, local])}  # only adds


def test_app_settings_only_tighten():
    from kohda.cloud.settings import WorkspaceSettings, tighter

    got = tighter(WorkspaceSettings(messagesPerDay=None, messagesPerChat=10, webSearch=False), WorkspaceSettings(messagesPerDay=3, messagesPerChat=20, voice=False))
    assert (got.messagesPerDay, got.messagesPerChat, got.webSearch, got.voice, got.images) == (3, 10, False, False, True)


def test_the_confirm_card_leaves_out_file_ids():
    from kohda.chat.presenter import fields_of

    body = {"photo": {"upload": "up:d48a8cc9a52e42e1"}, "clips": ["up:hubfile00001", "up:hubfile00002"], "title": "Up: a tour"}
    assert fields_of(body) == [["Clips", "2 files"], ["Title", "Up: a tour"]]


WELCOME = """welcome:
  title: Welcome to the Hub
  text: Hi {name}, I'm Kohda.
  tour: /home?tour=1
  connect: [google_calendar, nothing_like_it]
  topics:
    - label: CMA Builder
      ask: Explain the CMA Builder
"""


def test_the_welcome_for_someone_new(cloud, monkeypatch):  # noqa: F811
    from kohda.cloud import connections

    monkeypatch.setattr(connections, "available", lambda app: True)
    client, sign_in, _ = cloud
    pack = files()
    pack["agent"] = AGENT.replace("blocked:", WELCOME + "blocked:", 1)
    ws = _team(client, sign_in)
    app, key = _connect(client, ws)
    client.post(f"/apps/{app['panelId']}/pack", json=pack, headers=key)
    project = f"/workspaces/{ws}/projects/{app['projectId']}"
    prid = client.get(f"{project}/profile").json()["latest"]["id"]
    assert client.post(f"{project}/profiles/{prid}/approve").status_code == 200
    s = client.post(f"/panel/{app['panelId']}/session", json={"token": _token(app["secret"], app["panelId"], role="agent"), "origin": HUB}).json()
    assert s["welcome"] == {"title": "Welcome to the Hub", "text": "Hi Sam, I'm Kohda.", "tour": "/home?tour=1", "connect": ["google_calendar"],
                            "topics": [{"label": "CMA Builder", "ask": "Explain the CMA Builder"}]}
    # Kohda's own site is signed in already; only the chat's people get an address with a ticket in it
    link = f"/workspaces/{ws}/connections/google_calendar/link"
    assert client.post(link).status_code == 404
    client.post("/auth/sign-out")
    assert client.post(link).status_code == 401
    got = client.post(link, headers={"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws})
    assert got.status_code == 200 and "ticket" in got.json()["url"]


def test_a_welcome_must_be_usable():
    from kohda.agent_folder.skills import _welcome

    assert _welcome(None, "x") is None
    for bad in ({"title": "Hi"}, {"text": "Hi", "topics": [{"label": "CMA"}]}, {"text": "Hi", "tour": "https://evil.test"}, {"text": "Hi", "tour": "//evil.test"}):
        with pytest.raises(ValueError):
            _welcome(bad, "AGENT.md")


def test_an_apps_own_ai_agents(cloud):  # noqa: F811
    """Its admins make them, its people use them, and an agent there still works on the app."""
    client, sign_in, model = cloud
    ws = _team(client, sign_in)  # Ann owns the workspace in Kohda
    inside = client.post(f"/workspaces/{ws}/agents", json={"name": "Team only", "useFor": "x", "instructions": "secret plan", "tools": []}).json()
    client.put(f"/workspaces/{ws}/agents/{inside['id']}/shared", json={"shared": True})
    app, key = _connect(client, ws)
    client.post(f"/apps/{app['panelId']}/pack", json=files(), headers=key)
    project = f"/workspaces/{ws}/projects/{app['projectId']}"
    prid = client.get(f"{project}/profile").json()["latest"]["id"]
    client.post(f"{project}/profiles/{prid}/approve")
    client.post("/auth/sign-out")

    def person(sub: str, role: str) -> dict:
        s = client.post(f"/panel/{app['panelId']}/session", json={"token": _token(app["secret"], app["panelId"], role=role, sub=sub), "origin": HUB}).json()
        return {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}

    boss, other_boss, user = person("b1", "admin"), person("b2", "admin"), person("u1", "agent")
    url, body = f"/workspaces/{ws}/agents", {"name": "Marketer", "useFor": "Captions", "instructions": "Be bold.", "tools": ["web"]}

    # nothing of the workspace's shows; only admins make one, and it's on for everyone at once
    assert client.get(url, headers=boss).json()["agents"] == [] and client.get(url, headers=boss).json()["canManage"]
    assert client.get(f"{url}/{inside['id']}", headers=boss).status_code == 404
    mine = client.get(url, headers=user).json()
    assert (mine["agents"], mine["ready"], mine["canManage"]) == ([], [], False)
    assert client.post(url, json=body, headers=user).status_code == 403 and client.post(f"{url}/ready/marketing", headers=user).status_code == 403
    made = client.post(url, json=body, headers=boss).json()
    assert made["shared"] and made["canEdit"]
    [seen] = client.get(url, headers=user).json()["agents"]
    assert seen["name"] == "Marketer" and seen["instructions"] == "" and not seen["canEdit"] and not seen["canShare"]
    for refused in (client.put(f"{url}/{made['id']}", json={**body, "version": 1}, headers=user), client.delete(f"{url}/{made['id']}", headers=user),
                    client.put(f"{url}/{made['id']}/shared", json={"shared": False}, headers=user), client.get(f"{url}/{made['id']}/versions", headers=user)):
        assert refused.status_code == 403
    assert client.put(f"{url}/{made['id']}", json={**body, "version": 1}, headers=other_boss).json()["version"] == 2
    support = client.post(f"{url}/ready/support", headers=boss).json()
    assert "support" not in [r["key"] for r in client.get(url, headers=boss).json()["ready"]]  # it's there now

    # a chat with it: its instructions, its tools and the app's; not the tools to change agents
    model.replies += [ai(call("load_skill", {"name": "listings"}, "s1")), ai(call("app_call", {"method": "GET", "path": "/listings"}, "a1"))]
    chat = client.post("/ask", json={"text": "Promote my listing", "agentId": made["id"]}, headers=user).json()
    assert chat["agent"] == {"id": made["id"], "name": "Marketer", "removed": False} and chat["pending"][0]["browser"]["path"] == "/listings"
    system = model.seen[-1][0].content
    assert "Be bold." in system and "You are the assistant inside the Hub" in system
    bound = set(model.bound[-1])
    assert {"load_skill", "app_call"} <= bound and not bound & {"save_agent", "read_agent", "use_agent", "delete_agent"}
    assert client.post("/ask", json={"text": "hi", "agentId": inside["id"]}, headers=user).status_code == 404

    # a plain chat: everyone's Kohda can bring one in, only an admin's can make one, after Confirm
    model.replies += [ai(text="Hi.")]
    client.post("/ask", json={"text": "hi"}, headers=user)
    assert "use_agent" in model.bound[-1] and not set(model.bound[-1]) & {"save_agent", "read_agent", "delete_agent"}
    model.replies += [ai(call("save_agent", {"name": "Recruiter", "use_for": "Hiring", "instructions": "Hire.", "tools": [], "summary": "Make a recruiter."}, "c1"))]
    asked = client.post("/ask", json={"text": "make an AI agent for hiring"}, headers=boss).json()
    assert dict(asked["pending"][0]["fields"])["Who"] == "Everyone in the app"
    model.replies += [ai(text="Ready.")]
    client.post(f"/threads/{asked['id']}/confirm", headers=boss)
    assert [a["name"] for a in client.get(url, headers=user).json()["agents"]] == ["Marketer", "Recruiter", "Support Agent"]

    # switched off: only the admins see it, and the person's chat with it stops
    assert client.put(f"{url}/{made['id']}/shared", json={"shared": False}, headers=other_boss).json()["shared"] is False
    assert made["id"] not in [a["id"] for a in client.get(url, headers=user).json()["agents"]]
    assert made["id"] in [a["id"] for a in client.get(url, headers=boss).json()["agents"]]
    assert client.post("/ask", json={"text": "more", "threadId": chat["id"]}, headers=user).json()["error"]["code"] == "agent_removed"
    assert client.delete(f"{url}/{support['id']}", headers=boss).status_code == 204

    # the workspace's own page doesn't show the app's; Ann, who owns it, can add her Kohda agents to the app
    sign_in(client, ANN)
    assert [a["name"] for a in client.get(url).json()["agents"]] == ["Team only"]
    client.post("/auth/sign-out")
    ann = client.post(f"/panel/{app['panelId']}/session", headers={}, json={"token": _token(app["secret"], app["panelId"], role="admin", sub="a1", email=ANN.email), "origin": HUB}).json()
    ann = {"Authorization": f"Bearer {ann['session']}", "X-Kohda-Workspace": ws}
    [hers] = [r for r in client.get(url, headers=ann).json()["ready"] if r.get("fromKohda")]
    assert hers["name"] == "Team only" and not any(r.get("fromKohda") for r in client.get(url, headers=boss).json()["ready"])
    assert client.post(f"{url}/ready/{hers['key']}", headers=boss).status_code == 404
    assert client.post(f"{url}/ready/{hers['key']}", headers=ann).json()["shared"]
