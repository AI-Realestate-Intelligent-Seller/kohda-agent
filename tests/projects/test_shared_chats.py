"""A chat's share link over HTTP: who may open it, what it shows, and when it stops."""

from __future__ import annotations

import io
import zipfile

from fakes import ai
from fastapi.testclient import TestClient

from test_panel import ORIGIN, _ready_panel, _token
from test_projects_api import ANN, BEN, _team, cloud  # noqa: F401

CAT = ("cat.txt", b"meow", "text/plain")


def _chat(client, model, ws: str) -> tuple[dict, dict]:
    h = {"X-Kohda-Workspace": ws}
    model.replies += [ai(text="The **secret** plan.")]
    up = client.post("/uploads", files={"file": CAT}, headers=h).json()
    made = client.post("/ask", json={"text": "What's the plan?", "attachments": [{k: up[k] for k in ("id", "name", "mimeType")}]}, headers=h)
    assert made.status_code == 200, made.text
    return made.json(), h


def test_a_share_link(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    chat, h = _chat(client, model, ws)
    url = f"/threads/{chat['id']}/share"
    assert client.get(url, headers=h).json() == {"share": None}
    share = client.put(url, json={"who": "workspace"}, headers=h).json()["share"]
    assert share["url"].startswith("http://web.test/share/") and share["who"] == "workspace"
    path = "/shared/" + share["url"].rsplit("/", 1)[1]

    stranger = TestClient(client.app)
    assert stranger.get(path).status_code == 401
    sign_in(client, BEN)
    seen = client.get(path)
    assert seen.status_code == 200 and seen.headers["x-robots-tag"].startswith("noindex")
    assert [m["text"] for m in seen.json()["messages"]] == ["What's the plan?", "The **secret** plan."]
    attached = chat["messages"][0]["files"][0]
    assert attached["id"] not in seen.text and client.get(f"{path}/files/{attached['id']}/content").status_code == 404
    assert client.put(url, json={"who": "anyone"}, headers=h).status_code == 404  # Ben can't change Ann's chat
    assert client.get(f"/threads/{chat['id']}/download", headers=h).status_code == 404
    sign_in(client, type(ANN)(provider="google", subject="g-eve", email="eve@example.test", name="Eve"))
    assert client.get(path).status_code == 403

    sign_in(client, ANN)
    model.replies += [ai(text="Later words.")]
    client.post("/ask", json={"text": "More", "threadId": chat["id"]}, headers=h)
    assert "Later words." not in client.get(path).text  # a copy, until it's updated
    again = client.put(url, json={"who": "anyone"}, headers=h).json()["share"]
    assert again["url"] == share["url"] and "Later words." in stranger.get(path).text
    client.delete(url, headers=h)
    assert stranger.get(path).json()["error"]["code"] == "share_off"
    newer = client.put(url, json={"who": "anyone"}, headers=h).json()["share"]
    assert newer["url"] != share["url"]  # the old link never comes back
    path = "/shared/" + newer["url"].rsplit("/", 1)[1]
    client.delete(f"/threads/{chat['id']}", headers=h)
    assert stranger.get(path).status_code == 404


def test_a_link_stops_when_its_person_leaves(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    sign_in(client, BEN)
    chat, h = _chat(client, model, ws)
    path = "/shared/" + client.put(f"/threads/{chat['id']}/share", json={"who": "anyone"}, headers=h).json()["share"]["url"].rsplit("/", 1)[1]
    stranger = TestClient(client.app)
    assert stranger.get(path).status_code == 200
    ben = client.get("/auth/me").json()["user"]["id"]
    sign_in(client, ANN)
    assert client.delete(f"/workspaces/{ws}/members/{ben}").status_code in (200, 204)
    assert stranger.get(path).status_code == 404


def test_options_over_http(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    chat, h = _chat(client, model, ws)
    one = f"/threads/{chat['id']}"
    answer = chat["messages"][1]["id"]
    assert client.put(f"{one}/messages/{answer}/bookmark", json={"on": True}, headers=h).json() == {"bookmarked": True}
    assert client.get("/threads/bookmarks", headers=h).json() == [
        {"threadId": chat["id"], "id": answer, "text": "The secret plan.", "title": "What's the plan?"}]
    assert client.get(one, headers=h).json()["messages"][1]["bookmarked"] is True
    assert client.patch(one, json={"archived": True}, headers=h).json()["archived"] is True
    assert client.get("/threads", headers=h).json() == [] and len(client.get("/threads?archived=true", headers=h).json()) == 1
    got = client.get(f"{one}/download", headers=h)
    assert got.headers["content-type"] == "application/zip" and "attachment" in got.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(got.content)) as pack:
        assert pack.read("What's the plan/files/cat.txt") == b"meow"
        assert "The **secret** plan." in pack.read("What's the plan/chat.txt").decode()
    model.replies += [ai(text="Another plan.")]
    edited = client.post("/ask", json={"text": "What else?", "threadId": chat["id"], "editId": chat["messages"][0]["id"]}, headers=h).json()
    assert [m["text"] for m in edited["messages"]] == ["What else?", "Another plan."] and edited["archived"] is False
    assert edited["messages"][0]["files"][0]["id"] == chat["messages"][0]["files"][0]["id"]


def test_an_apps_user_shares_only_by_link(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    _, panel, secret = _ready_panel(client, model, ws)
    s = client.post(f"/panel/{panel['publicId']}/session", json={"token": _token(secret, panel["publicId"]), "origin": ORIGIN}).json()
    app = TestClient(client.app, headers={"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws})
    model.replies += [ai(text="Two tasks.")]
    chat = app.post("/ask", json={"text": "My tasks?"}).json()
    url = f"/threads/{chat['id']}/share"
    assert app.put(url, json={"who": "workspace"}).status_code == 400
    link = app.put(url, json={"who": "anyone"}).json()["share"]["url"]
    assert "Two tasks." in TestClient(client.app).get("/shared/" + link.rsplit("/", 1)[1]).text
