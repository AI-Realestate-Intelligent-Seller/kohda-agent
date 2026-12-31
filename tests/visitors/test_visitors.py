"""Kohda on a public website (visitors/): what a visitor can do, the limits, the message form, the settings, and the
one-click install. The website and the app's inquiry form are fakes."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "projects"))
from fakes import ai, call  # noqa: E402
from test_coding_desk import desk_env  # noqa: E402, F401  (the fixture)
from test_projects_api import ANN, BEN, _onboard, _team, cloud  # noqa: E402, F401  (the fixture)

from kohda.coding import service as desk  # noqa: E402
from kohda.visitors import service as visitors  # noqa: E402
from kohda.visitors import website  # noqa: E402

SITE = "https://shop.test"
VISITOR = "visitor-0000000000000001"
HOME = "<html><head><title>Shop</title></head><body><a href='/delivery'>Delivery</a><p>" + "We sell clean air. " * 20 + "</p></body></html>"


@pytest.fixture
def web(monkeypatch):
    """The internet: pages by address, and what was posted. `down` makes the inquiry form fail."""
    net = {"pages": {"/": HOME, "/delivery": "<title>Delivery</title><p>We deliver in two days.</p>"}, "posted": [], "down": False}

    async def request(method, url, *, body=None, seconds=12):
        if method == "POST":
            net["posted"].append((url, body))
            return (422, {}, b'{"message": "email is not allowed"}') if net["down"] else (201, {}, b"{}")
        page = net["pages"].get(url.removeprefix(SITE)) if url.startswith(SITE) else None
        return (200, {"content-type": "text/html; charset=utf-8"}, page.encode()) if page else (404, {}, b"")

    monkeypatch.setattr(website, "request", request)
    return net


def _settings(client, model, ws, **changes) -> tuple[str, dict]:
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/visitors"
    body = {"enabled": True, "origins": [SITE], "contactUrl": f"{SITE}/contact", "perVisitor": 15, "perDay": 300, **changes}
    saved = client.put(base, json=body)
    assert saved.status_code == 200, saved.text
    for _ in range(100):
        view = client.get(base).json()
        if view["pagesAt"]:
            return base, view
        time.sleep(0.02)
    raise AssertionError("the website wasn't read")


def _post(client, view, what, **body):
    return client.post(f"/visit/{view['publicId']}/{what}", json={"origin": SITE, "visitor": VISITOR, **body})


def _code(res) -> str:
    return res.json()["error"]["code"]


def test_a_visitor_asks_with_no_account(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    base, view = _settings(client, model, ws, notes="Open on Sundays.")
    assert [p["url"] for p in view["pages"]] == [f"{SITE}/", f"{SITE}/delivery"] and view["publicId"].startswith("vis_")
    assert f'data-visitors="{view["publicId"]}"' in view["scriptTag"]

    client.cookies.clear()  # nobody is signed in from here
    opened = _post(client, view, "open").json()
    assert opened["name"] == "Shop" and opened["messages"] == [] and opened["contactUrl"] == f"{SITE}/contact"
    model.seen.clear(), model.bound.clear()
    model.replies.append(ai(text="In two days."))
    got = _post(client, view, "ask", text="How fast is delivery?")
    assert got.status_code == 200, got.text
    assert got.json()["messages"] == [{"role": "visitor", "text": "How fast is delivery?"}, {"role": "kohda", "text": "In two days."}]

    # only what's public, and one tool: a form
    assert model.bound == [["leave_message"]]
    said = json.dumps([m.content for m in model.seen[0]])
    assert "We deliver in two days." in said and "Open on Sundays." in said
    for private in ("/api/tasks", "project_profile", "to-do list app", "ann@example.test", "run_sql"):
        assert private not in said

    # the chat comes back for this visitor only
    chat = got.json()["chat"]
    assert len(_post(client, view, "open", chat=chat).json()["messages"]) == 2
    other = client.post(f"/visit/{view['publicId']}/open", json={"origin": SITE, "visitor": "visitor-0000000000000002", "chat": chat})
    assert other.json()["messages"] == []
    model.replies.append(ai(text="Yes."))
    assert len(_post(client, view, "ask", chat=chat, text="Sundays too?").json()["messages"]) == 4
    assert [m.type for m in model.seen[-1]] == ["system", "human", "ai", "human"]
    assert client.get(base).status_code == 401  # the settings stay behind the sign-in


def test_limits(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, view = _settings(client, model, ws, perVisitor=2, perDay=3)
    model.replies.extend(ai(text="ok") for _ in range(9))

    def ask(n: int, **headers):
        return client.post(f"/visit/{view['publicId']}/ask", json={"origin": SITE, "visitor": f"visitor-{n:016d}", "text": "hi"}, headers=headers)

    assert [ask(1).status_code for _ in range(3)] == [200, 200, 429]
    assert _code(ask(1)) == "visitor_limit"
    assert ask(2).status_code == 200 and _code(ask(3)) == "site_limit"  # 3 answered: the whole site's limit
    assert len(model.replies) == 6  # a refused question never reaches the AI


def test_one_network_cannot_use_it_all_up(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, view = _settings(client, model, ws, perVisitor=1)
    model.replies.extend(ai(text="ok") for _ in range(9))
    codes = [client.post(f"/visit/{view['publicId']}/ask", json={"origin": SITE, "visitor": f"visitor-{n:016d}", "text": "hi"},
                         headers={"cf-connecting-ip": "203.0.113.9"}).status_code for n in range(6)]
    assert codes == [200] * visitors.PER_ADDRESS + [429] * 2  # a new visitor id each time doesn't help


def test_off_or_on_another_website(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    base, view = _settings(client, model, ws)
    elsewhere = client.post(f"/visit/{view['publicId']}/open", json={"origin": "https://copy.test", "visitor": VISITOR})
    assert elsewhere.status_code == 403 and _code(elsewhere) == "origin_not_allowed"
    assert client.get(base).json()["waitingOrigins"] == ["https://copy.test"]
    body = {"enabled": True, "origins": [SITE], "dismiss": ["https://copy.test"]}
    assert client.put(base, json=body).json()["waitingOrigins"] == []
    client.put(base, json={**body, "enabled": False})
    assert _code(_post(client, view, "open")) == _code(_post(client, view, "ask", text="hi")) == "visitors_off"
    assert client.post("/visit/vis_nope/open", json={"origin": SITE, "visitor": VISITOR}).status_code == 404
    assert _code(client.put(base, json={"enabled": True, "origins": []})) == "origins_required"


def test_the_message_form(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    base, view = _settings(client, model, ws)
    pid = base.split("/")[4]
    visitors.repo().sites[pid].inquiry = {"url": "https://api.shop.test/inquiries", "body": {  # type: ignore[attr-defined]
        "firstName": "{first_name}", "lastName": "{last_name}", "email": "{email}", "subject": "Website chat", "message": "{message}"}}

    model.replies.append(ai(call("leave_message", {"name": "Dana Fox", "message": "A quote for 3 rooms"}, "c1"), text="Check this."))
    got = _post(client, view, "ask", text="I want a quote, I'm Dana Fox").json()
    assert got["draft"] == {"name": "Dana Fox", "email": "", "message": "A quote for 3 rooms"} and not got["sent"]
    assert web["posted"] == []  # nothing goes out before Send

    form = {"chat": got["chat"], "name": "Dana Fox", "email": "dana@fox.test", "message": "A quote for {email} rooms"}
    assert _code(_post(client, view, "send", **{**form, "email": "nope"})) == "bad_message"
    sent = _post(client, view, "send", **form).json()
    assert sent["sent"] and sent["draft"] is None and all(m["role"] != "note" for m in sent["messages"])
    assert web["posted"] == [("https://api.shop.test/inquiries", {  # what they typed is never read as a placeholder
        "firstName": "Dana", "lastName": "Fox", "email": "dana@fox.test", "subject": "Website chat", "message": "A quote for {email} rooms"})]
    assert _code(_post(client, view, "send", **form)) == "nothing_to_send"

    # the app refuses it: Kohda keeps it, the owner sees why and tries again
    web["down"] = True
    model.replies.append(ai(call("leave_message", {"message": "Call me back"}, "c2")))
    _post(client, view, "ask", chat=got["chat"], text="Also call me")
    assert "The visitor sent the message to the team." in model.seen[-1][-1].content
    assert _post(client, view, "send", **{**form, "message": "Call me back"}).json()["sent"]
    newest = client.get(base).json()["messages"][0]
    assert newest["message"] == "Call me back" and not newest["delivered"] and "email is not allowed" in newest["error"]
    web["down"] = False
    assert client.post(f"{base}/messages/{newest['id']}/retry").json()["messages"][0]["delivered"]
    assert len(client.delete(f"{base}/messages/{newest['id']}").json()["messages"]) == 1

    sign_in(client, BEN)  # a member reads the settings, not what visitors wrote, and changes nothing
    assert client.get(base).json()["messages"] == []
    assert client.put(base, json={"enabled": False}).status_code == 403
    assert client.post(f"{base}/install").status_code == 403


def test_a_failing_ai_tells_the_visitor_nothing(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, view = _settings(client, model, ws)
    res = _post(client, view, "ask", text="hi")  # no reply scripted: the model raises
    assert res.status_code == 503 and _code(res) == "assistant_failed" and "key" not in res.json()["error"]["message"]


SUMMARY = """The chat button shows on every page. Messages arrive in your CRM's inquiries.

Site address: https://shop.test
Contact page: /contact
Inquiry address: `https://api.shop.test/api/inquiries`
Inquiry body: `{"firstName": "{first_name}", "email": "{email}", "subject": "Website chat", "message": "{message}"}`"""


def test_add_to_the_public_website(desk_env, web):  # noqa: F811
    client, sign_in, model, fake, _ = desk_env
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/visitors"
    made = client.post(f"{base}/install")
    assert made.status_code == 201, made.text
    view = made.json()
    assert view["install"]["status"] == "building" and not view["enabled"]
    assert f'data-visitors="{view["publicId"]}"' in fake.sent[-1][1]
    assert _code(client.post(f"{base}/install")) == "install_running"

    url = f"/workspaces/{ws}/projects/{project['id']}/coding/{view['install']['taskId']}"
    fake.changes = ("file_1", {"summary": SUMMARY, "base": "abc", "files": [{"path": "app/layout.tsx", "status": "changed", "content": "eA=="}]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"
    assert not client.get(base).json()["enabled"]  # only once it's approved
    assert client.post(f"{url}/approve").json()["status"] == "merged"
    on = client.get(base).json()
    assert on["enabled"] and on["origins"] == [SITE, "https://todo-prod.vercel.app"]
    assert on["contactUrl"] == f"{SITE}/contact" and on["inquiryUrl"] == "https://api.shop.test/api/inquiries"
    site = desk and visitors.repo().sites[project["id"]]  # type: ignore[attr-defined]
    assert site.inquiry["body"]["firstName"] == "{first_name}"
    assert _post(client, on, "open").status_code == 200


def test_what_the_install_found_is_checked():
    body = {"email": "{email}", "message": "{message}"}
    assert visitors.inquiry_from("https://api.shop.test/x", body)
    for url, b in [("http://api.shop.test/x", body), ("https://api.shop.test/x", {"email": "{email}"}), ("https://api.shop.test/x", "{email}{message}")]:
        assert visitors.inquiry_from(url, b) is None
