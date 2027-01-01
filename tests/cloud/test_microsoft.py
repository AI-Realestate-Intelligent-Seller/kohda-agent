"""Microsoft's connected apps (Outlook Mail, Outlook Calendar, OneDrive): connecting each on its own with PKCE, several
accounts, token refresh and "needs reconnecting", disconnecting, the tools against a faked Microsoft Graph, and what
happens when Microsoft isn't set up. Microsoft is never called."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, unquote, urlparse

import httpx
import pytest
from fakes import ai, call
from test_cloud import ANN, cloud  # noqa: F401 - the cloud-mode app fixture

from kohda.cloud import connections
from kohda.cloud.models import Tokens, now
from kohda.connectors import http as apps_http
from kohda.connectors import microsoft
from kohda.connectors.http import ToolError
from kohda.core import config
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError

AUTH = "https://login.microsoftonline.com/common/oauth2/v2.0"
KEY = "test-token-key"


@pytest.fixture
def ms(cloud, monkeypatch):  # noqa: F811 - the fixture imported above
    """Microsoft set up, Ann signed in, with a workspace."""
    client, sign_in, model = cloud
    s = config.settings()
    for key, value in {"token_key": KEY, "microsoft_client_id": "ms-id", "microsoft_client_secret": "ms-secret"}.items():
        monkeypatch.setattr(s, key, value)
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    me = client.get("/auth/me").json()["user"]["id"]
    return client, model, ws, me


def _fake_microsoft(monkeypatch, handler) -> None:
    """Microsoft's sign-in and Graph's /me, for the calls cloud/connections.py makes itself."""
    real = httpx.AsyncClient
    monkeypatch.setattr(connections.httpx, "AsyncClient", lambda *a, **kw: real(transport=httpx.MockTransport(handler)))


def _listed(client, ws: str) -> dict[str, dict]:
    return {c["provider"]: c for c in client.get(f"/workspaces/{ws}/connections").json()}


def _start(client, ws: str, app: str) -> dict[str, list[str]]:
    res = client.get(f"/connections/{app}/start", params={"workspace": ws}, follow_redirects=False)
    assert res.status_code == 302 and res.headers["location"].startswith(f"{AUTH}/authorize?")
    return parse_qs(urlparse(res.headers["location"]).query)


def test_microsoft_apps_are_listed_as_not_set_up_without_settings(cloud, monkeypatch):  # noqa: F811
    client, sign_in, _ = cloud
    monkeypatch.setattr(config.settings(), "token_key", KEY)
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "One"}).json()["id"]
    listed = _listed(client, ws)
    for app, label in (("outlook_mail", "Outlook Mail"), ("outlook_calendar", "Outlook Calendar"), ("onedrive", "OneDrive")):
        assert listed[app]["label"] == label and listed[app]["group"] == "microsoft"
        assert listed[app]["available"] is False and listed[app]["account"] is None and listed[app]["several"] is True
    assert listed["gmail"]["available"] is True  # the others are untouched
    res = client.get("/connections/outlook_mail/start", params={"workspace": ws}, follow_redirects=False)
    assert res.status_code == 501 and "isn't set up" in res.text
    assert client.get("/auth/microsoft/callback", params={"code": "c", "state": "s"}).status_code == 404
    monkeypatch.setattr(config.settings(), "microsoft_client_id", "ms-id")  # half set up is still off
    assert not connections.available("onedrive")


def test_connecting_microsoft_apps_one_by_one_with_pkce(ms, monkeypatch):
    client, _, ws, _ = ms
    mail, cal, drive = _start(client, ws, "outlook_mail"), _start(client, ws, "outlook_calendar"), _start(client, ws, "onedrive")
    scopes = {app: set(q["scope"][0].split()) for app, q in (("mail", mail), ("cal", cal), ("drive", drive))}
    assert {"offline_access", "User.Read", "Mail.ReadWrite", "Mail.Send"} <= scopes["mail"]
    assert "Calendars.ReadWrite" in scopes["cal"] and not any(s.startswith(("Mail", "Files")) for s in scopes["cal"])
    assert "Files.ReadWrite" in scopes["drive"] and not any(s.startswith(("Mail", "Calendars")) for s in scopes["drive"])
    assert mail["client_id"] == ["ms-id"] and mail["redirect_uri"] == ["http://testserver/auth/microsoft/callback"]
    assert mail["code_challenge_method"] == ["S256"] and mail["prompt"] == ["select_account"]
    assert "client_secret" not in mail

    accounts = {"code-home": "Ann@Outlook.test", "code-work": "ann@contoso.test"}
    challenge: list[str] = []
    tokens_asked: list[dict] = []

    def microsoft_api(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            tokens_asked.append(form)
            if form["code"] == "bad":
                return httpx.Response(400, json={"error": "invalid_grant"})
            verifier = form["code_verifier"]
            assert base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=") == challenge[-1]
            return httpx.Response(200, json={"access_token": f"{form['code']}-access", "refresh_token": "r",
                                             "expires_in": 3600, "scope": "Mail.ReadWrite Mail.Send"})
        assert request.url.path == "/v1.0/me"
        who = request.headers["authorization"].removeprefix("Bearer ").removesuffix("-access")
        return httpx.Response(200, json={"mail": None, "userPrincipalName": accounts[who]})

    _fake_microsoft(monkeypatch, microsoft_api)

    def connect(app: str, code: str, **extra: str) -> str:
        where = _start(client, ws, app)
        challenge.append(where["code_challenge"][0])
        back = client.get("/auth/microsoft/callback", params={"code": code, "state": where["state"][0], **extra},
                          follow_redirects=False)
        assert back.status_code == 302
        return back.headers["location"]

    assert connect("outlook_mail", "code-home") == f"http://web.test/w/{ws}/settings?connected=outlook_mail"
    form = tokens_asked[-1]
    assert form["client_id"] == "ms-id" and form["client_secret"] == "ms-secret" and form["grant_type"] == "authorization_code"
    assert form["redirect_uri"] == "http://testserver/auth/microsoft/callback"
    listed = _listed(client, ws)
    assert listed["outlook_mail"]["account"] == "ann@outlook.test" and listed["outlook_mail"]["reconnect"] is False
    assert listed["outlook_calendar"]["account"] is None and listed["onedrive"]["account"] is None

    # Refused, or cancelled: back to Settings with what happened; nothing saved.
    assert "connect_error=Microsoft+didn%27t+accept" in connect("outlook_calendar", "bad")
    assert "connect_error=You+cancelled" in connect("outlook_calendar", "", error="access_denied")
    assert _listed(client, ws)["outlook_calendar"]["account"] is None
    # A Gmail link can't come back through Microsoft's callback.
    gmail = parse_qs(urlparse(client.get("/connections/gmail/start", params={"workspace": ws}, follow_redirects=False)
                              .headers["location"]).query)
    wrong = client.get("/auth/microsoft/callback", params={"code": "code-home", "state": gmail["state"][0]}, follow_redirects=False)
    assert "connected=" not in wrong.headers["location"]

    # A second account of the same app: both kept, the first stays the default.
    connect("outlook_mail", "code-work")
    mail_row = _listed(client, ws)["outlook_mail"]
    assert [(a["account"], a["default"]) for a in mail_row["accounts"]] == [("ann@outlook.test", True), ("ann@contoso.test", False)]

    # Switching off: one account, then the app; the other apps stay.
    connect("onedrive", "code-home")
    path = f"/workspaces/{ws}/connections/outlook_mail"
    assert client.delete(path, params={"account": "ann@outlook.test"}).status_code == 204
    assert [a["account"] for a in _listed(client, ws)["outlook_mail"]["accounts"]] == ["ann@contoso.test"]
    assert client.delete(path).status_code == 204 and client.delete(path).status_code == 404
    listed = _listed(client, ws)
    assert listed["outlook_mail"]["account"] is None and listed["onedrive"]["account"] == "ann@outlook.test"


def test_microsoft_redirect_uri_from_settings(ms, monkeypatch):
    client, _, ws, _ = ms
    monkeypatch.setattr(config.settings(), "microsoft_redirect_uri", "https://app.test/api/auth/microsoft/callback")
    monkeypatch.setattr(config.settings(), "microsoft_tenant", "organizations")
    res = client.get("/connections/onedrive/start", params={"workspace": ws}, follow_redirects=False)
    where = urlparse(res.headers["location"])
    assert where.netloc == "login.microsoftonline.com" and where.path == "/organizations/oauth2/v2.0/authorize"
    assert parse_qs(where.query)["redirect_uri"] == ["https://app.test/api/auth/microsoft/callback"]


async def test_microsoft_tokens_refresh_and_say_when_they_need_reconnecting(ms, monkeypatch):
    client, _, ws, me = ms
    repo = client.app.state.cloud
    caller = Caller(id=f"{ws}:{me}", name="Ann", email="ann@example.test", role="owner")
    await repo.save_connection(ws, me, "outlook_mail", "ann@outlook.test", "", Tokens("old", "r1", now() - timedelta(minutes=1)), KEY)
    await repo.save_connection(ws, me, "outlook_mail", "ann@contoso.test", "", Tokens("work", "rw", now() + timedelta(hours=1)), KEY)
    asked: list[dict] = []
    answer = {"status": 200}

    def token_endpoint(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{AUTH}/token"
        asked.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
        if answer["status"] != 200:
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"access_token": "new", "refresh_token": "r2", "expires_in": 3600})

    _fake_microsoft(monkeypatch, token_endpoint)
    assert await connections.access_token(caller, "outlook_mail") == "new"  # the default, expired: refreshed
    assert asked[-1]["grant_type"] == "refresh_token" and asked[-1]["refresh_token"] == "r1" and "Mail.Send" in asked[-1]["scope"]
    home = await repo.connection_tokens(ws, me, "outlook_mail", KEY, "ann@outlook.test")
    assert (home.access, home.refresh) == ("new", "r2") and home.expires_at > now()
    work = await repo.connection_tokens(ws, me, "outlook_mail", KEY, "ann@contoso.test")
    assert (work.access, work.refresh) == ("work", "rw")  # the other account is left alone
    assert await connections.access_token(caller, "outlook_mail", account="ann@contoso.test") == "work"  # still good
    assert len(asked) == 1

    # Microsoft refuses the refresh (access removed): the chat is told, and Settings shows it needs reconnecting.
    answer["status"] = 400
    with pytest.raises(KohdaError) as why:
        await connections.access_token(caller, "outlook_mail", account="ann@contoso.test", force_refresh=True)
    assert why.value.code == "reconnect" and "Outlook Mail (ann@contoso.test)" in why.value.message
    row = _listed(client, ws)["outlook_mail"]
    assert row["reconnect"] is True
    assert {a["account"]: a["reconnect"] for a in row["accounts"]} == {"ann@outlook.test": False, "ann@contoso.test": True}
    # Connecting it again clears the mark.
    await repo.save_connection(ws, me, "outlook_mail", "ann@contoso.test", "", Tokens("again", "r3", now() + timedelta(hours=1)), KEY)
    assert _listed(client, ws)["outlook_mail"]["reconnect"] is False

    # No refresh token at all: the same.
    await repo.save_connection(ws, me, "onedrive", "ann@outlook.test", "", Tokens("x", None, now() - timedelta(minutes=5)), KEY)
    with pytest.raises(KohdaError):
        await connections.access_token(caller, "onedrive")
    assert _listed(client, ws)["onedrive"]["reconnect"] is True


@pytest.fixture
def graph(monkeypatch):
    """The Microsoft tools against a faked Graph: (seen requests, routes path → response)."""
    seen: list[httpx.Request] = []
    routes: dict[str, httpx.Response] = {}

    async def access_token(caller, app, *, account=None, force_refresh=False):
        return "fresh" if force_refresh else "ms-access"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        key = f"{request.method} {unquote(request.url.raw_path.decode()).split('?')[0]}"
        found = routes.get(key) or routes.get(f"{request.method} {request.url.host}")
        return found if found is not None else httpx.Response(404, json={"error": {"message": f"no route {key}"}})

    monkeypatch.setattr(connections, "access_token", access_token)
    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    yield seen, routes
    apps_http.use_http(None)


def _query(request: httpx.Request) -> dict[str, str]:
    return dict(request.url.params)


async def test_outlook_mail_tools(graph):
    seen, routes = graph
    who = Caller(id="wsp_1:usr_1", name="Ann", email="ann@example.test", role="owner")
    routes["GET /v1.0/me/messages"] = httpx.Response(200, json={"value": [
        {"id": "AAMkAD-123=", "conversationId": "c1", "subject": "Invoice", "receivedDateTime": "2026-12-01T10:00:00Z",
         "bodyPreview": "Please pay", "isRead": False, "from": {"emailAddress": {"name": "Bob", "address": "bob@x.test"}},
         "toRecipients": [{"emailAddress": {"address": "ann@outlook.test"}}]}]})
    found = json.loads(await microsoft.outlook_search(who, {"query": 'invoice "march"', "unread": True}))
    assert found == [{"id": "AAMkAD-123=", "thread_id": "c1", "from": "Bob <bob@x.test>", "to": "ann@outlook.test",
                      "subject": "Invoice", "date": "2026-12-01T10:00:00Z", "preview": "Please pay", "unread": True}]
    q = _query(seen[-1])
    assert q["$search"] == '"invoice  march isread:false"' and "$orderby" not in q
    assert seen[-1].headers["authorization"] == "Bearer ms-access"
    await microsoft.outlook_search(who, {"unread": True, "max": 99})
    q = _query(seen[-1])
    assert q["$orderby"] == "receivedDateTime desc" and q["$filter"] == "isRead eq false" and q["$top"] == "25"

    routes["GET /v1.0/me/messages/AAMkAD-123="] = httpx.Response(200, json={
        "subject": "Invoice", "from": {"emailAddress": {"address": "bob@x.test"}}, "body": {"content": " Please pay by Friday. "},
        "webLink": "https://outlook.live.com/x"})
    read = json.loads(await microsoft.outlook_read(who, {"id": "AAMkAD-123="}))
    assert read["text"] == "Please pay by Friday." and read["from"] == "bob@x.test"
    assert seen[-1].headers["prefer"] == 'outlook.body-content-type="text"'
    with pytest.raises(ToolError):
        await microsoft.outlook_read(who, {"id": "../me/drive"})

    draft = {"to": ["bob@x.test"], "subject": "Re: invoice", "body": "Paid.", "summary": "Draft to Bob"}
    assert microsoft._check_mail({**draft, "to": ["nope"]}) == "Not email addresses: nope."
    assert microsoft._check_mail({**draft, "subject": ""}) == "Give the email a subject."
    assert microsoft._check_mail({**draft, "subject": "", "reply_to": "AAMkAD-123="}) is None  # a reply keeps the subject
    routes["POST /v1.0/me/messages"] = httpx.Response(201, json={"id": "d1", "subject": "Re: invoice", "webLink": "https://o/d1"})
    ok, said = await microsoft.outlook_draft(who, draft)
    sent = json.loads(seen[-1].content)
    assert ok and json.loads(said)["open"] == "https://o/d1"
    assert sent["toRecipients"] == [{"emailAddress": {"address": "bob@x.test"}}] and sent["body"] == {"contentType": "Text", "content": "Paid."}
    routes["POST /v1.0/me/messages/AAMkAD-123=/createReply"] = httpx.Response(201, json={"id": "d2", "subject": "RE: Invoice"})
    ok, _ = await microsoft.outlook_draft(who, {**draft, "reply_to": "AAMkAD-123="})
    assert ok and json.loads(seen[-1].content)["comment"] == "Paid."

    routes["POST /v1.0/me/sendMail"] = httpx.Response(202)
    ok, said = await microsoft.outlook_send(who, {**draft, "cc": ["cat@x.test"]})
    sent = json.loads(seen[-1].content)
    assert ok and json.loads(said)["sent"] is True and sent["saveToSentItems"] is True
    assert sent["message"]["ccRecipients"] == [{"emailAddress": {"address": "cat@x.test"}}]
    routes["POST /v1.0/me/messages/AAMkAD-123=/reply"] = httpx.Response(202)
    assert (await microsoft.outlook_send(who, {**draft, "reply_to": "AAMkAD-123="}))[0]
    routes["POST /v1.0/me/sendMail"] = httpx.Response(403, json={"error": {"message": "Access is denied."}})
    ok, said = await microsoft.outlook_send(who, draft)
    assert not ok and "HTTP 403" in said and "Access is denied." in said


async def test_outlook_calendar_tools(graph):
    seen, routes = graph
    who = Caller(id="wsp_1:usr_1", name="Ann", email="ann@example.test", role="owner")
    routes["GET /v1.0/me/calendarView"] = httpx.Response(200, json={"value": [
        {"id": "e1", "subject": "Showing at 12 Oak St", "start": {"dateTime": "2026-12-24T10:00:00", "timeZone": "UTC"},
         "end": {"dateTime": "2026-12-24T11:00:00", "timeZone": "UTC"}, "location": {"displayName": "12 Oak St"},
         "attendees": [{"emailAddress": {"address": "bob@x.test"}}]},
        {"id": "e2", "subject": "Dentist", "start": {}, "end": {}}]})
    got = json.loads(await microsoft.outlook_events(who, {"start": "2026-12-24T00:00:00+05:00", "end": "2026-12-25", "query": "oak"}))
    assert [e["id"] for e in got["events"]] == ["e1"] and got["events"][0]["guests"] == ["bob@x.test"]
    q = _query(seen[-1])
    assert q["startDateTime"] == "2026-12-24T00:00:00+05:00" and q["endDateTime"] == "2026-12-25T00:00:00+00:00"
    assert seen[-1].headers["prefer"] == 'outlook.timezone="UTC"'
    assert await microsoft.outlook_events(who, {"query": "nothing like it"}) == "No events in that time."
    with pytest.raises(ToolError):
        await microsoft.outlook_events(who, {"start": "next tuesday"})

    event = {"title": "Showing", "start": "2026-12-24T15:00:00+05:00", "end": "2026-12-24T16:00:00+05:00",
             "guests": ["bob@x.test"], "location": "12 Oak St", "summary": "Add a showing"}
    assert microsoft._check_event(event) is None
    assert microsoft._check_event({**event, "end": "2026-12-24"}) == "Give both start and end as dates (an all-day event) or both as times."
    assert microsoft._check_event({**event, "end": "2026-12-24T09:00:00+05:00"}) == "The event ends before it starts."
    assert microsoft._check_event({**event, "start": "2026-12-24T15:00:00"}).endswith("needs its offset, e.g. 2026-12-24T15:00:00+05:00.")
    routes["POST /v1.0/me/events"] = httpx.Response(201, json={"subject": "Showing", "webLink": "https://o/e"})
    ok, _ = await microsoft.outlook_add_event(who, event)
    body = json.loads(seen[-1].content)
    assert ok and body["start"] == {"dateTime": "2026-12-24T10:00:00", "timeZone": "UTC"} and body["isAllDay"] is False
    assert body["attendees"] == [{"emailAddress": {"address": "bob@x.test"}, "type": "required"}]
    ok, _ = await microsoft.outlook_add_event(who, {"title": "Open house", "start": "2026-12-26", "end": "2026-12-26", "summary": "x"})
    body = json.loads(seen[-1].content)
    assert body["isAllDay"] is True and body["end"] == {"dateTime": "2026-12-27T00:00:00", "timeZone": "UTC"}


async def test_onedrive_tools(graph):
    seen, routes = graph
    who = Caller(id="wsp_1:usr_1", name="Ann", email="ann@example.test", role="owner")
    item = {"id": "D4648F06C91D9D3D!54927", "name": "Bob's lease.txt", "size": 12, "file": {"mimeType": "text/plain"},
            "lastModifiedDateTime": "2026-11-01T09:00:00Z", "webUrl": "https://onedrive.live.com/x"}
    routes["GET /v1.0/me/drive/root/search(q='Bob''s lease')"] = httpx.Response(200, json={"value": [item]})
    found = json.loads(await microsoft.onedrive_search(who, {"query": "Bob's lease"}))
    assert found == [{"id": item["id"], "name": "Bob's lease.txt", "type": "text/plain", "modified": "2026-11-01T09:00:00Z",
                      "size": 12, "link": "https://onedrive.live.com/x"}]
    with pytest.raises(ToolError):
        await microsoft.onedrive_search(who, {"query": "  "})

    routes["GET /v1.0/me/drive/root/children"] = httpx.Response(200, json={"value": [{"id": "F1!22", "name": "Leases", "folder": {}}]})
    assert json.loads(await microsoft.onedrive_list(who, {}))[0]["type"] == "folder"
    routes["GET /v1.0/me/drive/items/F1!22/children"] = httpx.Response(200, json={"value": []})
    assert await microsoft.onedrive_list(who, {"folder_id": "F1!22"}) == "The folder is empty."
    with pytest.raises(ToolError):
        await microsoft.onedrive_list(who, {"folder_id": "../../me"})

    # Reading follows OneDrive's redirect to the download address, without sending the person's token there.
    routes[f"GET /v1.0/me/drive/items/{item['id']}"] = httpx.Response(200, json=item)
    routes[f"GET /v1.0/me/drive/items/{item['id']}/content"] = httpx.Response(302, headers={"location": "https://download.test/f"})
    routes["GET download.test"] = httpx.Response(200, content=b"Rent: $2,000")
    assert await microsoft.onedrive_read(who, {"id": item["id"]}) == "# Bob's lease.txt\n\nRent: $2,000"
    assert seen[-1].url.host == "download.test" and "authorization" not in seen[-1].headers
    routes["GET /v1.0/me/drive/items/F1!22"] = httpx.Response(200, json={"id": "F1!22", "name": "Leases", "folder": {}})
    assert "is a folder" in await microsoft.onedrive_read(who, {"id": "F1!22"})
    routes["GET /v1.0/me/drive/items/P1!11"] = httpx.Response(200, json={"name": "a.png", "file": {"mimeType": "image/png"}})
    assert "can't read as text" in await microsoft.onedrive_read(who, {"id": "P1!11"})


async def test_a_token_graph_turns_down_is_refreshed_once(graph):
    seen, _ = graph
    who = Caller(id="wsp_1:usr_1", name="Ann", email="ann@example.test", role="owner")

    def drive(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers["authorization"] == "Bearer ms-access":
            return httpx.Response(401, json={"error": {"message": "expired"}})
        return httpx.Response(200, json={"value": []})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(drive)))
    assert await microsoft.onedrive_list(who, {}) == "The folder is empty."
    assert [r.headers["authorization"] for r in seen] == ["Bearer ms-access", "Bearer fresh"]


def test_outlook_in_chat_and_for_agents(ms, monkeypatch):
    """Only the connected Microsoft apps' tools are offered; sending waits for Confirm; connect_account offers the others."""
    from kohda.agents import chat as agents_chat
    from kohda.agents.models import TOOLS

    client, model, ws, _ = ms
    h = {"X-Kohda-Workspace": ws}

    async def exchange(app, code, verifier=""):
        assert verifier  # PKCE's, made from the state
        return "ann@outlook.test", "", Tokens(access="ms-access", refresh="r", expires_at=now() + timedelta(hours=1))

    monkeypatch.setattr(connections, "exchange", exchange)
    where = _start(client, ws, "outlook_mail")
    client.get("/auth/microsoft/callback", params={"code": "c", "state": where["state"][0]}, follow_redirects=False)

    seen: list[httpx.Request] = []

    def graph_api(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202) if request.url.path.endswith("/sendMail") else httpx.Response(200, json={"value": []})

    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(graph_api)))
    try:
        model.replies.extend([ai(call("outlook_search", {"query": "invoice"}, "r1")), ai(text="Nothing yet.")])
        asked = client.post("/ask", headers=h, json={"text": "any invoices in outlook?"}).json()
        bound = model.bound[-1]
        assert {"outlook_search", "outlook_read", "outlook_draft", "outlook_send", "connect_account"} <= set(bound)
        assert "onedrive_search" not in bound and "outlook_events" not in bound and "gmail_search" not in bound
        assert "Searched your Outlook email" in asked["messages"][-1]["steps"]

        mail = {"to": ["bob@x.test"], "subject": "Hi", "body": "Hello.", "summary": "Send Bob a hello."}
        model.replies.extend([ai(call("outlook_send", mail, "s1")), ai(text="Sent.")])
        asked = client.post("/ask", headers=h, json={"text": "send bob hello", "threadId": asked["id"]}).json()
        assert asked["pending"][0]["label"] == "Send an email" and not any(r.url.path.endswith("/sendMail") for r in seen)
        client.post(f"/threads/{asked['id']}/confirm", headers=h)
        assert json.loads(next(r for r in seen if r.url.path.endswith("/sendMail")).content)["message"]["subject"] == "Hi"

        model.replies.extend([ai(call("connect_account", {"provider": "onedrive"}, "c1")), ai(text="Tap to connect.")])
        asked = client.post("/ask", headers=h, json={"text": "find my lease in onedrive", "threadId": asked["id"]}).json()
        button = asked["messages"][-1]["buttons"][0]
        assert button["label"] == "Connect OneDrive" and button["value"].startswith("/connections/onedrive/start?workspace=")
    finally:
        apps_http.use_http(None)

    # Agents can be given the Microsoft apps as tools.
    assert {"outlook_mail": "Outlook Mail", "outlook_calendar": "Outlook Calendar", "onedrive": "OneDrive"}.items() <= TOOLS.items()
    assert {"outlook_mail", "outlook_calendar", "onedrive"} <= set(agents_chat.SAVE_TOOL["input_schema"]["properties"]["tools"]["items"]["enum"])
