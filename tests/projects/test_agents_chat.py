"""Agents in a chat: made and changed after Confirm, and held to their tools in their own chat, in a normal chat and after
a Confirm."""

from __future__ import annotations

import pytest
from fakes import ai, call
from test_agents_api import _add
from test_projects_api import ANN, BEN, _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda import connectors
from kohda.cloud import connections

LONG = "Write captions. " + "Be brief. " * 400  # over the 2,000 characters other cards are cut at
NEW = {"name": "Caption Writer", "use_for": "Social captions", "instructions": LONG, "tools": ["web"], "summary": "Make a caption agent."}


def _ask(client, ws: str, text: str = "hi", **more):
    return client.post("/ask", json={"text": text, **more}, headers={"X-Kohda-Workspace": ws})


def _decide(client, ws: str, thread: str, what: str = "confirm"):
    return client.post(f"/threads/{thread}/{what}", headers={"X-Kohda-Workspace": ws})


def _agents(client, ws: str) -> list[dict]:
    return client.get(f"/workspaces/{ws}/agents").json()["agents"]


def _system(model) -> str:
    content = model.seen[-1][0].content
    return content if isinstance(content, str) else str(content)


@pytest.fixture
def gmail(monkeypatch):
    """Gmail and Drive connected, with fake tools; what ran is recorded."""
    ran: list[str] = []

    async def connected(caller):
        return {"gmail": ("ann@example.test",), "google_drive": ("ann@example.test",)}

    async def read(caller, name, args, accounts):
        ran.append(name)
        return "found"

    async def run_action(caller, body):
        ran.append(body["tool"])
        return True, "drafted"

    monkeypatch.setattr(connections, "connected", connected)
    monkeypatch.setattr(connectors, "read", read)
    monkeypatch.setattr(connectors, "run_action", run_action)
    return ran


def test_made_in_chat_after_confirm(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    model.replies += [ai(call("save_agent", NEW, "c1"))]
    t = _ask(client, ws, "make a caption agent").json()
    fields = dict(t["pending"][0]["fields"])
    assert t["pending"][0]["label"] == "Create agent: Caption Writer"
    assert fields["Instructions"] == LONG.strip() and fields["Who"] == "Only you"  # all of it is on the card
    assert _agents(client, ws) == []
    assert _decide(client, ws, t["id"], "cancel").status_code == 200 and _agents(client, ws) == []

    model.replies += [ai(call("save_agent", NEW, "c2")), ai(text="It's ready.")]
    _ask(client, ws, "again, please", threadId=t["id"])
    done = _decide(client, ws, t["id"]).json()
    assert "✓ Make a caption agent." in done["messages"][-1]["steps"]
    [made] = _agents(client, ws)
    assert made["name"] == "Caption Writer" and made["tools"] == ["web"] and not made["shared"]


def test_changed_in_chat_and_a_clash_is_refused(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    a = _add(client, ws)
    change = {"agent_id": a["id"], "version": 1, "instructions": "Shorter.", "summary": "Make captions shorter."}
    model.replies += [ai(call("save_agent", change, "c1")), ai(text="Couldn't.")]
    t = _ask(client, ws, "shorter").json()
    assert [f[0] for f in t["pending"][0]["fields"]] == ["New instructions"]
    url = f"/workspaces/{ws}/agents/{a['id']}"
    client.put(url, json={"name": "Writer", "useFor": "Captions", "instructions": "Someone else's.", "tools": [], "version": 1})
    done = _decide(client, ws, t["id"]).json()  # changed since the card was shown
    assert not done["pending"] and "(failed)" in done["messages"][-1]["steps"][-1]
    assert client.get(url).json()["instructions"] == "Someone else's."


def test_an_agents_own_chat_has_only_its_tools(cloud, gmail):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    a = _add(client, ws)  # web and Drive, not Gmail
    model.replies += [ai(call("gmail_search", {"query": "x"}, "c1"), call("drive_search", {"query": "x"}, "c2")), ai(text="Done.")]
    t = _ask(client, ws, agentId=a["id"]).json()
    assert t["agent"] == {"id": a["id"], "name": "Writer", "removed": False}
    assert gmail == ["drive_search"]  # the call to Gmail was refused
    assert "drive_search" in model.bound[-1] and "gmail_search" not in model.bound[-1] and "use_agent" not in model.bound[-1]
    assert "Write short captions." in _system(model)
    model.replies += [ai(call("delete_agent", {"agent_id": a["id"], "summary": "Delete it."}, "c3")), ai(text="No.")]
    assert not _ask(client, ws, "delete yourself", threadId=t["id"]).json()["pending"]


def test_in_a_normal_chat_the_limit_lasts_for_the_question(cloud, gmail):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    drive = _add(client, ws)
    mail = _add(client, ws, name="Mail", tools=["gmail"])
    model.replies += [ai(call("use_agent", {"agent_id": drive["id"]}, "c1"), call("use_agent", {"agent_id": mail["id"]}, "c2")),
                      ai(call("use_agent", {"agent_id": mail["id"]}, "c3"), call("gmail_search", {"query": "x"}, "c4")),
                      ai(text="Done.")]
    t = _ask(client, ws, "write a caption").json()
    assert gmail == [] and "Used Writer" in t["messages"][-1]["steps"] and "Used Mail" not in t["messages"][-1]["steps"]
    assert "gmail_search" in model.bound[0] and "gmail_search" not in model.bound[1]
    model.replies += [ai(call("gmail_search", {"query": "x"}, "c5")), ai(text="Found.")]
    _ask(client, ws, "now my mail", threadId=t["id"])
    assert gmail == ["gmail_search"]  # the next question is Kohda's own again


def test_the_limit_holds_after_confirm(cloud, gmail):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    mail = _add(client, ws, name="Mail", tools=["gmail"])
    draft = {"to": ["bo@example.test"], "subject": "Hi", "body": "Hello", "summary": "Draft an email to Bo."}
    model.replies += [ai(call("use_agent", {"agent_id": mail["id"]}, "c1")), ai(call("gmail_draft", draft, "c2"))]
    t = _ask(client, ws, "draft it").json()
    assert t["pending"], t["messages"]
    model.replies += [ai(call("drive_search", {"query": "x"}, "c3")), ai(text="Done.")]
    done = _decide(client, ws, t["id"])
    assert done.status_code == 200 and gmail == ["gmail_draft"]


def test_a_change_waiting_when_its_agent_loses_the_tool(cloud, gmail):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    mail = _add(client, ws, name="Mail", tools=["gmail"])
    draft = {"to": ["bo@example.test"], "subject": "Hi", "body": "Hello", "summary": "Draft an email to Bo."}
    model.replies += [ai(call("gmail_draft", draft, "c1")), ai(text="Done.")]
    t = _ask(client, ws, "draft it", agentId=mail["id"]).json()
    client.put(f"/workspaces/{ws}/agents/{mail['id']}", json={"name": "Mail", "useFor": "x", "instructions": "x", "tools": [], "version": 1})
    done = _decide(client, ws, t["id"]).json()
    assert gmail == ["gmail_draft"] and not done["pending"]  # they confirmed that very card
    assert "gmail_search" not in model.bound[-1]


def test_a_removed_agents_chat_stays_readable(cloud, gmail):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    a = _add(client, ws)
    url = f"/workspaces/{ws}/agents/{a['id']}"
    client.put(f"{url}/shared", json={"shared": True})
    sign_in(client, BEN)
    model.replies += [ai(text="Hello.")]
    t = _ask(client, ws, agentId=a["id"]).json()
    sign_in(client, ANN)
    client.put(f"{url}/shared", json={"shared": False})
    sign_in(client, BEN)
    assert _ask(client, ws, agentId=a["id"]).status_code == 404
    late = _ask(client, ws, "more", threadId=t["id"])
    assert late.status_code == 409 and "removed" in late.json()["error"]["message"]
    seen = client.get(f"/threads/{t['id']}", headers={"X-Kohda-Workspace": ws}).json()
    assert seen["agent"]["removed"] and len(seen["messages"]) == 2


def test_not_in_project_chats(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    a = _add(client, ws)
    project = _onboard(client, model, ws)
    assert _ask(client, ws, agentId=a["id"], projectId=project["id"]).status_code == 400
    model.replies += [ai(call("use_agent", {"agent_id": a["id"]}, "c1")), ai(text="No.")]
    assert _ask(client, ws, projectId=project["id"]).json()["agent"] is None
    assert "use_agent" not in model.bound[-1]
