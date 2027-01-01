"""What Kohda can change in the connected apps: each request exactly, what is refused before a card, and that an event or
file is touched only when it is the one the card named. No service is ever called."""

from __future__ import annotations

import base64
import json
from datetime import timedelta
from email import message_from_bytes, policy

import httpx
import pytest
from fakes import ai, call
from test_cloud import ANN, cloud  # noqa: F401 - the cloud-mode app fixture
from test_microsoft import _fake_microsoft, graph, ms  # noqa: F401 - fixtures

from kohda import connectors
from kohda.cloud import connections, oauth
from kohda.cloud.models import Tokens, now
from kohda.core.caller import Caller

WHO = Caller(id="wsp_1:usr_1", name="Ann", email="ann@example.test", role="owner")
MAIL = {"to": ["bob@x.test"], "subject": "Friday", "body": "See you at 3."}


async def change(tool: str, **args):
    _, run, check = connectors.CHANGES[tool]
    assert check(args) is None, check(args)
    return await run(WHO, args)


def refused(tool: str, **args) -> str:
    problem = connectors.CHANGES[tool][2](args)
    assert problem
    return problem


async def test_gmail_sends_and_replies_in_the_thread(graph):  # noqa: F811
    seen, routes = graph
    routes["POST /gmail/v1/users/me/messages/send"] = httpx.Response(200, json={"id": "m2"})
    ok, said = await change("gmail_send", **MAIL)
    assert ok and json.loads(said)["sent"] is True and "threadId" not in json.loads(seen[-1].content)
    routes["GET /gmail/v1/users/me/messages/abc12345"] = httpx.Response(200, json={"threadId": "t1", "payload": {"headers": [
        {"name": "Message-Id", "value": "<one@x.test>"}, {"name": "References", "value": "<zero@x.test>"}]}})
    assert (await change("gmail_send", **MAIL, reply_to="abc12345"))[0]
    sent = json.loads(seen[-1].content)
    mail = message_from_bytes(base64.urlsafe_b64decode(sent["raw"]), policy=policy.default)
    assert sent["threadId"] == "t1" and mail["In-Reply-To"] == "<one@x.test>" and mail["References"] == "<zero@x.test> <one@x.test>"
    assert mail["To"] == "bob@x.test" and mail.get_content().strip() == "See you at 3."
    assert "Not email addresses" in refused("gmail_send", **{**MAIL, "to": ["bob"]})
    assert "15000" in refused("gmail_send", **{**MAIL, "body": "x" * 15_001})  # more than a card shows


async def test_a_google_account_without_gmail_is_said_plainly(graph):  # noqa: F811
    _, routes = graph
    routes["POST /gmail/v1/users/me/drafts"] = httpx.Response(400, json={"error": {"message": "Precondition check failed."}})
    ok, said = await change("gmail_draft", **MAIL)
    assert not ok and "has no Gmail inbox" in said


async def test_connecting_gmail_checks_for_an_inbox(monkeypatch):
    box = {"status": 400}

    def google(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/userinfo"):
            return httpx.Response(200, json={"email": "ann@work.test"})
        if request.url.path.endswith("/profile"):
            return httpx.Response(box["status"], json={"error": {"message": "Mail service not enabled"}})
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "scope": "x"})

    monkeypatch.setattr(oauth, "credentials", lambda provider: ("id", "secret"))
    _fake_microsoft(monkeypatch, google)
    with pytest.raises(connections.ConnectError, match="ann@work.test: This Google account has no Gmail inbox"):
        await connections.exchange("gmail", "code")
    assert (await connections.exchange("google_calendar", "code"))[0] == "ann@work.test"
    box["status"] = 500  # any other trouble doesn't stop it
    assert (await connections.exchange("gmail", "code"))[0] == "ann@work.test"


async def test_an_unanswered_change_is_never_just_repeated(monkeypatch, graph):  # noqa: F811
    from kohda.connectors import http as apps_http

    def slow(request):
        raise httpx.ReadTimeout("slow")

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(slow)))
    ok, said = await change("gmail_send", **MAIL)
    assert not ok and "may or may not have gone through" in said


@pytest.mark.parametrize(("prefix", "path", "title"), [
    ("calendar", "/calendar/v3/calendars/primary/events/evt_1", "summary"), ("outlook", "/v1.0/me/events/evt_1", "subject")])
async def test_an_event_changes_only_when_it_is_the_one_named(graph, prefix, path, title):  # noqa: F811
    seen, routes = graph
    routes[f"GET {path}"] = httpx.Response(200, json={title: "Showing at 12 Oak"})
    routes[f"PATCH {path}"] = httpx.Response(200, json={title: "Showing at 14 Oak"})
    routes[f"DELETE {path}"] = httpx.Response(204)
    one = {"id": "evt_1", "event": "showing at 12 oak"}
    ok, _ = await change(f"{prefix}_change_event", **one, new_title="Showing at 14 Oak")
    assert ok and json.loads(seen[-1].content) == {title: "Showing at 14 Oak"}
    assert (await change(f"{prefix}_change_event", **one, start="2027-01-05", end="2027-01-05"))[0]
    assert "start" in json.loads(seen[-1].content)
    assert (await change(f"{prefix}_delete_event", **one))[0] and seen[-1].method == "DELETE"
    for tool in (f"{prefix}_change_event", f"{prefix}_delete_event"):
        before = len(seen)
        ok, said = await change(tool, id="evt_1", event="Dentist", **({"location": "x"} if "change" in tool else {}))
        assert not ok and "Nothing was changed" in said and [r.method for r in seen[before:]] == ["GET"]
    assert refused(f"{prefix}_change_event", **one) == "Say what changes."
    assert refused(f"{prefix}_change_event", **one, start="2027-01-05T10:00:00+00:00") == "Give both start and end."


async def test_drive_creates_and_changes_files(graph):  # noqa: F811
    seen, routes = graph
    routes["POST /upload/drive/v3/files"] = httpx.Response(200, json={"id": "f1", "name": "Plan", "webViewLink": "https://d/f1"})
    ok, said = await change("drive_create", name="Plan", kind="document", content="# Hi ü")
    sent = seen[-1].content.decode()
    assert ok and json.loads(said)["link"] == "https://d/f1" and "# Hi ü" in sent and "google-apps.document" in sent
    assert seen[-1].headers["content-type"].startswith("multipart/related; boundary=") and seen[-1].url.params["uploadType"] == "multipart"
    fid = "file-123456789"
    routes[f"GET /drive/v3/files/{fid}"] = httpx.Response(200, json={"name": "Leads", "mimeType": "application/vnd.google-apps.spreadsheet"})
    routes[f"PATCH /upload/drive/v3/files/{fid}"] = routes[f"PATCH /drive/v3/files/{fid}"] = httpx.Response(200, json={})
    ok, _ = await change("drive_change", id=fid, file="Leads", content="a,b", new_name="Leads 2027")
    assert ok and seen[-2].headers["content-type"].startswith("text/csv") and json.loads(seen[-1].content) == {"name": "Leads 2027"}
    before = len(seen)
    assert "called 'Leads'" in (await change("drive_change", id=fid, file="Other", content="x"))[1] and len(seen) == before + 1
    routes[f"GET /drive/v3/files/{fid}"] = httpx.Response(200, json={"name": "a.pdf", "mimeType": "application/pdf"})
    ok, said = await change("drive_change", id=fid, file="a.pdf", content="x")
    assert not ok and "can't write" in said and seen[-1].method == "GET"


async def test_onedrive_creates_and_changes_files(graph):  # noqa: F811
    seen, routes = graph
    routes["PUT /v1.0/me/drive/root:/my leads.csv:/content"] = httpx.Response(201, json={"id": "i1", "name": "my leads.csv"})
    assert (await change("onedrive_create", name="my leads.csv", content="a,b"))[0]
    assert seen[-1].url.params["@microsoft.graph.conflictBehavior"] == "fail"
    routes["PUT /v1.0/me/drive/root:/my leads.csv:/content"] = httpx.Response(409, json={})
    assert "already there" in (await change("onedrive_create", name="my leads.csv", content="a,b"))[1]
    routes["GET /v1.0/me/drive/items/ITEM123"] = httpx.Response(200, json={"id": "ITEM123", "name": "n.txt"})
    routes["PUT /v1.0/me/drive/items/ITEM123/content"] = httpx.Response(200, json={"name": "n.txt"})
    assert (await change("onedrive_change", id="ITEM123", file="n.txt", content="new"))[0] and seen[-1].content == b"new"
    routes["PUT /v1.0/me/drive/items/ITEM123/content"] = httpx.Response(403, json={})
    assert "connect OneDrive again" in (await change("onedrive_change", id="ITEM123", file="n.txt", content="new"))[1]
    assert "only .txt" in refused("onedrive_change", id="ITEM123", file="n.docx", content="new")
    assert "only .txt" in refused("onedrive_create", name="../n.txt", content="new")


@pytest.mark.parametrize(("tool", "action", "on", "data", "request_line"), [
    ("fub_change", "Add a note", {}, {"personId": 7, "body": "Called"}, "POST /v1/notes"),
    ("fub_change", "Update a person", {"personId": 7}, {"stage": "Hot"}, "PUT /v1/people/7"),
    ("lofty_change", "Add a note", {}, {"leadId": 9, "content": "Hi", "isPin": False}, "POST /v1.0/notes"),
    ("lofty_change", "Update a lead", {"leadId": 9}, {"stage": "Hot"}, "PUT /v1.0/leads/9"),
    ("dotloop_change", "Change a loop's details", {"profileId": 1, "loopId": 2}, {"Financials": {"Purchase/Sale Price": "1"}},
     "PATCH /public/v2/profile/1/loop/2/detail"),
    ("github_change", "Comment", {"owner": "me", "repo": "to.do", "number": 4}, {"body": "Done"}, "POST /repos/me/to.do/issues/4/comments"),
])
async def test_named_actions(graph, tool, action, on, data, request_line):  # noqa: F811
    seen, routes = graph
    routes[request_line] = httpx.Response(200, json={"id": 1})
    ok, said = await change(tool, action=action, on=on, data=data)
    assert ok, said
    assert json.loads(seen[-1].content) == data
    if "people" in request_line:
        assert seen[-1].url.params["mergeTags"] == "true"  # tags are added, never replaced
    if tool == "lofty_change":
        assert seen[-1].headers["x-error-status"] == "true"
        routes[request_line] = httpx.Response(200, json={"code": 200108, "message": "LEAD_NOT_EXIST"})
        ok, said = await change(tool, action=action, on=on, data=data)
        assert not ok and "LEAD_NOT_EXIST" in said  # Lofty can say 200 for a refusal


def test_named_actions_refuse_anything_else():
    assert "action must be" in refused("fub_change", action="Delete a person", on={"personId": 1}, data={"a": 1})
    assert "doesn't take: admin" in refused("fub_change", action="Update a person", on={"personId": 1}, data={"admin": True})
    assert "needs on" in refused("fub_change", action="Update a person", data={"stage": "x"})
    for bad in ("../x", "a/b", "1?x=1", "..", "a..b"):
        assert "needs on" in refused("github_change", action="Comment", on={"owner": "me", "repo": bad, "number": 1}, data={"body": "x"})
    assert "also needs: body" in refused("github_change", action="Comment", on={"owner": "me", "repo": "r", "number": 1}, data={"title": "x"})


async def test_refreshing_an_older_microsoft_connection_asks_only_for_what_was_allowed(ms, monkeypatch):  # noqa: F811
    _, _, ws, me = ms
    old = Tokens(access="old", refresh="r1", expires_at=now() - timedelta(minutes=1))
    await connections._repo.save_connection(ws, me, "onedrive", "ann@o.test", "Files.Read User.Read", old, "test-token-key")
    asked: list[str] = []

    def microsoft_says(request: httpx.Request) -> httpx.Response:
        asked.append(request.content.decode())
        return httpx.Response(200, json={"access_token": "new", "refresh_token": "r2", "expires_in": 3600})

    _fake_microsoft(monkeypatch, microsoft_says)
    who = Caller(id=f"{ws}:{me}", name="Ann", email="ann@example.test", role="owner")
    assert await connections.access_token(who, "onedrive") == "new"
    assert "scope=Files.Read+User.Read+offline_access" in asked[0]


def test_sending_from_gmail_waits_for_confirm_and_shows_every_word(cloud, monkeypatch):  # noqa: F811
    from kohda.connectors import http as apps_http
    from kohda.core import config

    client, sign_in, model = cloud
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    me = client.get("/auth/me").json()["user"]["id"]
    client.portal.call(connections._repo.save_connection, ws, me, "gmail", "ann@gmail.test", "", Tokens("a", "r", None), "test-token-key")
    seen: list[str] = []

    def google(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"id": "m1"})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(google)))
    try:
        h, body = {"X-Kohda-Workspace": ws}, "word " * 2000 + "the end"
        model.replies.extend([ai(call("gmail_send", {**MAIL, "body": body, "summary": "Send Bob the plan."}, "s1")), ai(text="Sent.")])
        asked = client.post("/ask", headers=h, json={"text": "send bob the plan"}).json()
        card = asked["pending"][0]
        assert card["label"] == "Send an email" and ["Account", "ann@gmail.test"] in card["fields"] and ["Body", body] in card["fields"]
        assert not seen
        done = client.post(f"/threads/{asked['id']}/confirm", headers=h).json()
        assert seen == ["/gmail/v1/users/me/messages/send"] and "✓ Send Bob the plan." in done["messages"][-1]["steps"]
    finally:
        apps_http.use_http(None)
