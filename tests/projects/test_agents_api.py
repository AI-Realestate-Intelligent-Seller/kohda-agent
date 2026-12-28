"""The Agents page's API: who sees, changes and shares what, versions, clashing edits and limits."""

from __future__ import annotations

from test_projects_api import ANN, BEN, _team, cloud  # noqa: F401  (the fixture)

from kohda.agents import models, service

WRITER = {"name": "Writer", "useFor": "Captions", "instructions": "Write short captions.", "tools": ["web", "google_drive"]}


def _add(client, ws: str, **changes) -> dict:
    made = client.post(f"/workspaces/{ws}/agents", json={**WRITER, **changes})
    assert made.status_code == 201, made.text
    return made.json()


def _names(client, ws: str) -> list[str]:
    return [a["name"] for a in client.get(f"/workspaces/{ws}/agents").json()["agents"]]


def test_private_agents_are_their_creators_alone(cloud):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    sign_in(client, BEN)
    bens = _add(client, ws, name="Ben's")
    assert bens["mine"] and bens["canEdit"] and not bens["canShare"] and not bens["shared"]
    url = f"/workspaces/{ws}/agents/{bens['id']}"
    assert client.put(f"{url}/shared", json={"shared": True}).status_code == 403  # a member can't share
    sign_in(client, ANN)  # the owner doesn't see it at all
    assert _names(client, ws) == []
    for got in (client.get(url), client.delete(url), client.get(f"{url}/versions"), client.put(url, json={**WRITER, "version": 1}),
                client.put(f"{url}/shared", json={"shared": True}), client.post(f"{url}/versions/1/restore", json={"version": 1})):
        assert got.status_code == 404


def test_shared_agents_are_used_by_all_and_changed_by_managers(cloud):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    a = _add(client, ws)
    url = f"/workspaces/{ws}/agents/{a['id']}"
    assert client.put(f"{url}/shared", json={"shared": True}).json()["shared"]
    other = client.post("/workspaces", json={"name": "Other"}).json()["id"]
    assert client.get(f"/workspaces/{other}/agents/{a['id']}").status_code == 404  # another workspace, same owner
    sign_in(client, BEN)
    assert _names(client, ws) == ["Writer"] and not client.get(url).json()["canEdit"]
    assert client.put(url, json={**WRITER, "version": 1}).status_code == 403
    assert client.delete(url).status_code == 403 and client.put(f"{url}/shared", json={"shared": False}).status_code == 403
    sign_in(client, ANN)
    assert client.put(f"{url}/shared", json={"shared": False}).status_code == 200
    sign_in(client, BEN)
    assert _names(client, ws) == [] and client.get(url).status_code == 404


def test_versions_restore_and_clashing_edits(cloud):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    url = f"/workspaces/{ws}/agents/{_add(client, ws)['id']}"
    assert client.put(url, json={**WRITER, "instructions": "Two.", "version": 1}).json()["version"] == 2
    late = client.put(url, json={**WRITER, "instructions": "Late.", "version": 1})
    assert late.status_code == 409 and client.get(url).json()["instructions"] == "Two."
    back = client.post(f"{url}/versions/1/restore", json={"version": 2}).json()
    assert back["version"] == 3 and back["instructions"] == WRITER["instructions"]
    assert [v["version"] for v in client.get(f"{url}/versions").json()] == [3, 2, 1]
    assert client.post(f"{url}/versions/9/restore", json={"version": 3}).status_code == 404
    assert client.delete(url).status_code == 204 and client.get(url).status_code == 404


def test_what_an_agent_may_hold(cloud, monkeypatch):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    for bad in ({"name": "  "}, {"name": "x" * 61}, {"useFor": "x" * 201}, {"instructions": "x" * 8001}, {"tools": ["shell"]},
                {"tools": ["supabase"]}):
        assert client.post(f"/workspaces/{ws}/agents", json={**WRITER, **bad}).status_code == 400, bad
    listed = client.get(f"/workspaces/{ws}/agents").json()
    for r in listed["ready"]:
        assert client.post(f"/workspaces/{ws}/agents/ready/{r['key']}").json()["mine"]
    assert client.post(f"/workspaces/{ws}/agents/ready/nope").status_code == 404
    monkeypatch.setattr(service, "MAX_PRIVATE", 3)
    assert client.post(f"/workspaces/{ws}/agents", json=WRITER).status_code == 409
    assert models.MAX_PRIVATE == 30


def test_when_the_creator_leaves(cloud):  # noqa: F811
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    people = client.get(f"/workspaces/{ws}/members").json()
    ben = next(m["id"] for m in people if m["email"] == BEN.email)
    assert client.patch(f"/workspaces/{ws}/members/{ben}", json={"role": "admin"}).status_code == 200
    sign_in(client, BEN)
    kept, private = _add(client, ws, name="Kept"), _add(client, ws, name="Private")
    client.put(f"/workspaces/{ws}/agents/{kept['id']}/shared", json={"shared": True})
    sign_in(client, ANN)
    assert client.delete(f"/workspaces/{ws}/members/{ben}").status_code in (200, 204)
    assert _names(client, ws) == ["Kept"] and private["id"] in service.repo().gone
    stuck = client.put(f"/workspaces/{ws}/agents/{kept['id']}/shared", json={"shared": False})
    assert stuck.status_code == 409 and stuck.json()["error"]["code"] == "creator_left"
    assert client.delete(f"/workspaces/{ws}/agents/{kept['id']}").status_code == 204


def test_sign_in_needed(cloud):  # noqa: F811
    client, _, _ = cloud
    assert client.get("/workspaces/wsp_x/agents").status_code == 401
