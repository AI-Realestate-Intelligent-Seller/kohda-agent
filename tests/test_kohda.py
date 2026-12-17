"""Kohda end to end with a scripted model and a fake Hub: no network, no API key."""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any

os.environ["KOHDA_ANTHROPIC_API_KEY"] = "test-not-a-key"
os.environ["KOHDA_SERVICE_KEY"] = "svc-test"
os.environ["KOHDA_DATABASE_URL"] = ""

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from kohda import api
from kohda.agent import OKAY, build_graph, clean_buttons
from kohda.api import Caller
from kohda.main import create_app
from kohda.service import KohdaError, Service
from kohda.skills import load_all
from kohda.store import MemoryStore

AGENT = Caller(id="u1", name="Sam Agent", email="sam@spacematch.test", role="agent", headers={"cookie": "sid=abc"})
STAFF = Caller(id="u2", name="Olive Ops", email="olive@spacematch.test", role="ops", headers={"cookie": "sid=def"})


class Script(BaseChatModel):
    """Replies with the next scripted AIMessage; records what it was sent."""

    replies: list[Any] = []
    seen: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "script"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        reply = self.replies.pop(0)
        reply.usage_metadata = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                                "input_token_details": {"cache_read": 60, "cache_creation": 10}}
        return ChatResult(generations=[ChatGeneration(message=reply)])


def call(name: str, args: dict, cid: str) -> dict:
    return {"name": name, "args": args, "id": cid, "type": "tool_call"}


def ai(*calls: dict, text: str = "") -> AIMessage:
    return AIMessage(content=text, tool_calls=list(calls))


@pytest.fixture(autouse=True)
def hub_records(monkeypatch):
    """What the Hub has on the person (about.py). Tests never call a real Hub."""
    from kohda import about

    records = {"/users/me": {"name": "Sam Agent", "phone": "312-555-0100", "licenseNo": "475.1", "bio": None},
               "/listings/pick": [{"id": "L1", "address": "1 Main St", "status": "Active", "agentEmail": "Sam@spacematch.test", "sellerPhone": "999"},
                                  {"id": "L2", "address": "9 Other Rd", "status": "Active", "agentEmail": "else@spacematch.test"}]}
    reads: list[str] = []

    async def get_json(caller, path, timeout=5.0):
        reads.append(path)
        return records.get(path)

    monkeypatch.setattr(api, "get_json", get_json)
    about._kept.clear()
    records["reads"] = reads
    return records


@pytest.fixture
def hub_calls(monkeypatch):
    made: list[tuple] = []

    async def fake(caller, method, path, body=None):
        made.append((caller.email, method, path, body))
        if path.startswith("/listings"):
            return True, json.dumps([{"address": "1 Main St", "status": "Active"}, {"address": "2 Oak Ave", "status": "Closed"}])
        if path == "/users/me" and method == "GET":
            return True, json.dumps({"name": "Sam Agent", "bio": "old bio"})
        if path.endswith("/share") and method == "POST":
            return True, json.dumps({"url": "https://hub.example/f/seller-intake?link=x", "prefilled": ["fullName"]})
        if path == "/coding/plans" and method == "POST":
            return True, json.dumps({"sessionId": "sesn_0123456789", "file": "plan-1797253050.md"})
        if path == "/users/me" and method == "PATCH":
            return True, json.dumps({"ok": True})
        return False, "The Hub refused this (404): Not found"

    monkeypatch.setattr(api, "call", fake)
    return made


def make(replies: list[AIMessage]) -> tuple[Service, Script, MemoryStore]:
    model = Script(replies=replies, seen=[])
    store = MemoryStore()
    return Service(build_graph(model, InMemorySaver()), store), model, store


def assert_valid_history(messages: list) -> None:
    """Every tool call is answered before the conversation moves on (what Anthropic requires)."""
    open_ids: set[str] = set()
    for m in messages:
        if isinstance(m, ToolMessage):
            open_ids.discard(m.tool_call_id)
        elif isinstance(m, (AIMessage, HumanMessage)):
            assert not open_ids, f"unanswered tool calls {open_ids} before {type(m).__name__}"
            if isinstance(m, AIMessage):
                open_ids = {c["id"] for c in m.tool_calls}


async def history(svc: Service, thread_id: str) -> list:
    state = await svc.graph.aget_state(svc._cfg(thread_id))
    return state.values["messages"]


async def test_lookup_flow(hub_calls):
    svc, model, store = make([
        ai(call("load_skill", {"name": "listings"}, "c1")),
        ai(call("api_read", {"path": "/listings?scope=mine"}, "c2")),
        ai(text="You have 1 active listing: 1 Main St."),
    ])
    view = await svc.ask(AGENT, "What are my active listings?", None)
    assert hub_calls == [("sam@spacematch.test", "GET", "/listings?scope=mine", None)]
    assert view["messages"][0] == {"role": "user", "text": "What are my active listings?", "at": view["messages"][0]["at"]}
    answer = view["messages"][1]
    assert answer["text"] == "You have 1 active listing: 1 Main St."
    assert answer["steps"] == ["Checked Listings"]
    assert view["pending"] == []
    assert await store.questions_today(AGENT.id) == 1
    # the skill text reached the model, and the system prompt lists the skills
    second_call = model.seen[1]
    assert "Skills you can load" in second_call[0].content
    assert any(isinstance(m, ToolMessage) and "Launch checklist" in m.content for m in second_call)
    assert_valid_history(await history(svc, view["id"]))


async def test_action_waits_then_runs_on_confirm(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "profile"}, "c1")),
        ai(call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"bio": "I help Chicago families buy and sell homes."},
                               "summary": "Replace your profile bio with the new one."}, "c2")),
        ai(text="Done: your bio is updated."),
    ])
    view = await svc.ask(AGENT, "Write a professional bio and replace mine", None)
    assert hub_calls == []  # nothing changed yet
    assert len(view["pending"]) == 1
    card = view["pending"][0]
    assert card["label"] == "Profile & settings"
    assert card["summary"] == "Replace your profile bio with the new one."
    assert card["fields"] == [["Bio", "I help Chicago families buy and sell homes."]]

    view = await svc.confirm(AGENT, view["id"])
    assert hub_calls == [("sam@spacematch.test", "PATCH", "/users/me", {"bio": "I help Chicago families buy and sell homes."})]
    assert view["pending"] == []
    assert view["messages"][-1]["text"] == "Done: your bio is updated."
    assert "✓ Replace your profile bio with the new one." in view["messages"][-1]["steps"]
    assert store.actions[0]["status"] == "done"
    assert_valid_history(await history(svc, view["id"]))

    with pytest.raises(KohdaError) as error:  # a second tap does nothing
        await svc.confirm(AGENT, view["id"])
    assert error.value.status == 409


async def test_cancel_changes_nothing(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "profile"}, "c1"),
           call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"phone": "312 555 0100"}, "summary": "Change your phone to (312) 555-0100."}, "c2")),
        ai(text="Your phone is (312) 555-0100... wait, nothing changed."),
    ])
    view = await svc.ask(AGENT, "change my phone", None)
    assert len(view["pending"]) == 1
    view = await svc.cancel(AGENT, view["id"])
    assert hub_calls == []
    assert view["pending"] == []
    assert view["messages"][-1]["text"].endswith(OKAY)
    assert store.actions[0]["status"] == "cancelled"
    assert_valid_history(await history(svc, view["id"]))


async def test_asking_something_else_expires_the_change(hub_calls):
    svc, model, store = make([
        ai(call("load_skill", {"name": "profile"}, "c1"),
           call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"title": "Broker"}, "summary": "Change your title to Broker."}, "c2")),
        ai(text="It's Thursday."),
    ])
    view = await svc.ask(AGENT, "set my title to Broker", None)
    view = await svc.ask(AGENT, "actually, what day is it?", view["id"])
    assert hub_calls == []
    assert store.actions[0]["status"] == "expired"
    assert view["messages"][-1]["text"] == "It's Thursday."
    assert any("Not done: Change your title to Broker." in s for item in view["messages"] for s in item.get("steps", []))
    messages = await history(svc, view["id"])
    assert_valid_history(messages)
    assert any(isinstance(m, ToolMessage) and "asked something else" in m.content for m in messages)
    assert len(model.seen) == 2  # expiring didn't cost a model call


async def test_refusals(hub_calls):
    svc, model, store = make([
        ai(call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"bio": "x" * 30}, "summary": "Change bio."}, "c1"),
           call("api_read", {"path": "/new-leads/board"}, "c2"),
           call("load_skill", {"name": "new-leads"}, "c3"),
           call("api_action", {"method": "POST", "path": "/users/me/delete-request", "summary": "Delete your account."}, "c4")),
        ai(text="I can't do those."),
    ])
    view = await svc.ask(AGENT, "do risky things", None)
    assert hub_calls == [] and store.actions == [] and view["pending"] == []
    results = {m.tool_call_id: m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage)}
    assert "Load the skill first: profile" in results["c1"].content and results["c1"].status == "error"
    assert "not in any skill" in results["c2"].content  # staff-only for an agent
    assert "No such skill" in results["c3"].content
    assert "not available" in results["c4"].content or "not in any skill" in results["c4"].content


async def test_staff_skill_and_failed_action(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "new-leads"}, "c1"),
           call("api_action", {"method": "POST", "path": "/new-leads/abc/call", "body": {"result": "No answer"}, "summary": "Log a no-answer call on Maria Lopez."}, "c2")),
        ai(text="The Hub didn't accept it: not found."),
    ])
    view = await svc.ask(STAFF, "log a no answer call on Maria", None)
    view = await svc.confirm(STAFF, view["id"])
    assert hub_calls[0][:3] == ("olive@spacematch.test", "POST", "/new-leads/abc/call")
    assert store.actions[0]["status"] == "failed"
    assert any(s.startswith("✗ Log a no-answer call") for s in view["messages"][-1]["steps"])


async def test_threads_are_private_and_deletable(hub_calls):
    svc, _, store = make([ai(text="Hi!")])
    view = await svc.ask(AGENT, "hello", None)
    with pytest.raises(KohdaError) as error:
        await svc.thread(STAFF, view["id"])
    assert error.value.status == 404
    assert [t["id"] for t in await svc.list_threads(AGENT)] == [view["id"]]
    await svc.delete(AGENT, view["id"], svc.graph.checkpointer)
    assert await svc.list_threads(AGENT) == []


async def test_daily_limit(hub_calls, monkeypatch):
    from kohda import config

    svc, _, store = make([ai(text="one")])
    monkeypatch.setattr(config.settings(), "daily_limit", 1)
    await svc.ask(AGENT, "first", None)
    with pytest.raises(KohdaError) as error:
        await svc.ask(AGENT, "second", None)
    assert error.value.status == 429


def _b64(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def test_http_auth_and_admin():
    app = create_app(model_factory=lambda: Script(replies=[], seen=[]))
    user = {"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent"}
    with TestClient(app) as http:
        assert http.get("/health").json() == {"ok": True}
        assert http.get("/status").status_code == 401
        assert http.get("/status", headers={"X-Kohda-Key": "wrong", "X-Kohda-User": _b64(user)}).status_code == 401
        ok = http.get("/status", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64(user)})
        assert ok.status_code == 200 and ok.json()["name"] == "Kohda" and ok.json()["usedToday"] == 0
        assert http.get("/admin/actions", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64(user)}).status_code == 403
        admin = {**user, "role": "admin"}
        assert http.get("/admin/usage?days=7", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64(admin)}).json()["days"] == 7
        missing = http.get("/threads/nope", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64(user)})
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_agent_folder_defines_the_assistant(tmp_path):
    """Another business = another folder: name, app, roles, blocked paths and skills all come from the files."""
    from kohda import skills as sk

    (tmp_path / "skills").mkdir()
    (tmp_path / "AGENT.md").write_text(
        "---\nname: Nova\napp: the Clinic Portal\ntimezone: Europe/London\napi: {prefix: /v2}\n"
        "roles: {staff: [nurse], admin: [owner]}\nblocked:\n  - DELETE ^/patients/[^/]+$\n---\nYou are Nova, for a clinic.\n"
    )
    (tmp_path / "skills" / "patients.md").write_text(
        "---\nname: patients\ntitle: Patients\ndescription: Patient records.\nendpoints:\n"
        "  - GET /patients/{id}\n  - DELETE /patients/{id}\n---\nHow patients work.\n"
    )
    agent, found = sk.load_all(tmp_path)
    assert (agent.name, agent.app, agent.App, agent.api_prefix) == ("Nova", "the Clinic Portal", "The Clinic Portal", "/v2")
    assert agent.staff_roles == {"nurse"} and agent.admin_roles == {"owner"}
    assert agent.is_blocked("DELETE", "/patients/p1") and not agent.is_blocked("GET", "/patients/p1")
    assert list(found) == ["patients"]


def test_spacematch_agent_rules():
    from kohda import skills as sk

    a = sk.agent()
    assert a.name == "Kohda" and a.staff_roles == {"admin", "ops"}
    staff_all = [s.name for s in sk.visible(True)]
    assert sk.check("PATCH", "/users/me", ["profile"], False)[1] is None
    assert sk.check("PATCH", "/users/u9", ["team-admin"], True)[1] is None
    assert "not available" in (sk.check("DELETE", "/users/u9", staff_all, True)[1] or "")
    assert "not available" in (sk.check("POST", "/card-payments/start", staff_all, True)[1] or "")
    prompt = sk.system_prompt(False)
    assert prompt.startswith("You are Kohda") and "the Hub's own API" in prompt and "{app}" not in prompt
    # The database tool: reading and previewing change nothing (no card); a real change always waits for Confirm.
    assert a.is_instant("POST", "/admin-db/query") and a.is_instant("POST", "/admin-db/preview")
    assert not a.is_instant("POST", "/admin-db/execute")
    assert sk.check("POST", "/admin-db/execute", ["database"], True)[1] is None
    # A task's database change goes live with Approve (itself behind Confirm); there's no separate route for it.
    assert sk.check("GET", "/coding/tasks/t1/database", ["coding-desk"], True)[1] is None
    assert "not in any skill" in (sk.check("POST", "/coding/tasks/t1/database", ["coding-desk"], True)[1] or "")
    # Calendar: a person's own (private: never in a shared channel). Making a connect link and copying now need no
    # card; adding an event or switching copying does. The sign-in itself and opening a link are the browser's.
    cal = next(s for s in sk.visible(False) if s.name == "calendar")
    assert cal.private and not cal.staff_only
    assert a.is_instant("POST", "/connect-links") and a.is_instant("POST", "/calendar/sync")
    assert not a.is_instant("POST", "/calendar/events") and not a.is_instant("PATCH", "/calendar/me")
    assert sk.check("POST", "/calendar/events", ["calendar"], False)[1] is None
    assert sk.check("POST", "/connect-links", ["connectors"], False)[1] is None
    assert sk.check("GET", "/listings/pick", ["connectors"], False)[1] is None
    con = next(s for s in sk.visible(False) if s.name == "connectors")
    assert '"app": "google-mail", "listingId"' in con.body
    assert a.is_blocked("GET", "/calendar/connect") and a.is_blocked("GET", "/connect-links/abc")
    assert "not in any skill" in (sk.check("POST", "/admin-db/execute", [s.name for s in sk.visible(False)], False)[1] or "")


async def test_private_skill_refused_in_shared_channel(hub_calls):
    """The database and Coding desk skills never work where others can read the answer (a Slack channel)."""
    from dataclasses import replace

    shared = replace(STAFF, channel="slack_channel")
    svc, _, store = make([
        ai(call("load_skill", {"name": "database"}, "c1"),
           call("api_action", {"method": "POST", "path": "/admin-db/query", "body": {"sql": "select 1"}, "summary": "Count listings."}, "c2")),
        ai(text="Ask me that in a direct message."),
    ])
    view = await svc.ask(shared, "how many listings are live?", None)
    results = {m.tool_call_id: m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage)}
    assert results["c1"].status == "error" and "direct message" in results["c1"].content
    assert results["c2"].status == "error" and hub_calls == [] and store.actions == []

    dm = replace(STAFF, channel="slack_dm")
    svc, _, store = make([
        ai(call("load_skill", {"name": "database"}, "d1")),
        ai(call("api_action", {"method": "POST", "path": "/admin-db/query", "body": {"sql": "select count(*) from listings"},
                               "summary": "Count the listings."}, "d2")),
        ai(text="There are 13."),
    ])
    await svc.ask(dm, "how many listings?", None)
    assert hub_calls == [("olive@spacematch.test", "POST", "/admin-db/query", {"sql": "select count(*) from listings"})]
    assert store.actions == []  # instant: no Confirm card for a read


async def test_reel_order_from_attached_clips(hub_calls):
    """Attached files reach the model as ids; "$new_uuid" becomes one stable UUID; the order runs only on Confirm."""
    order = {"requestId": "$new_uuid", "tier": "quick",
             "options": {"purpose": "just_listed", "style": "trending", "palette": "black_gold"},
             "clips": [{"id": "up:clip1", "role": "talk"}]}
    svc, model, store = make([
        ai(call("load_skill", {"name": "reels"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/reel-studio/orders", "body": order,
                               "summary": "Order a free Short Reel (Just listed) from tour.mp4."}, "c2")),
        ai(text="Your Reel is in the editing queue."),
    ])
    files = [{"id": "up:clip1", "name": "tour.mp4", "mimeType": "video/mp4", "size": 45_000_000}]
    view = await svc.ask(AGENT, "Make a just listed reel from this", None, files)
    assert view["messages"][0]["files"] == [{"name": "tour.mp4", "mimeType": "video/mp4"}]
    first = model.seen[0][-1]
    assert any("tour.mp4 (video, 45.0 MB): id up:clip1" in b["text"] for b in first.content)
    card = view["pending"][0]
    assert card["label"] == "Reel Studio"
    assert ["Options › Style", "trending"] in card["fields"]
    assert not any(k == "Request id" for k, _ in card["fields"])  # generated ids stay off the card

    await svc.confirm(AGENT, view["id"])
    sent = hub_calls[0][3]
    assert hub_calls[0][1:3] == ("POST", "/reel-studio/orders")
    assert re.fullmatch(r"[0-9a-f-]{36}", sent["requestId"]) and sent["clips"] == order["clips"]
    assert sent["requestId"] == store.actions[0]["body"]["requestId"]  # the same id the log shows


def test_fill_ids_is_stable():
    from kohda.agent import fill_ids

    a = fill_ids({"x": "$new_uuid", "y": ["$new_uuid"]}, "call-1")
    assert a == fill_ids({"x": "$new_uuid", "y": ["$new_uuid"]}, "call-1")
    assert a["x"] != a["y"][0] and a != fill_ids({"x": "$new_uuid", "y": ["$new_uuid"]}, "call-2")


async def test_form_link_runs_at_once_with_buttons(hub_calls):
    """Making a form link is 'instant' (no Confirm card); show_buttons reaches the chat bubble; bad buttons are refused."""
    url = "https://hub.example/f/seller-intake?link=x"
    svc, model, store = make([
        ai(call("load_skill", {"name": "forms"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/forms/seller-intake/share",
                               "body": {"answers": {"fullName": "Maria Lopez"}},
                               "summary": "Make a Seller Intake link for Maria Lopez."}, "c2")),
        ai(call("show_buttons", {"buttons": [{"label": "Bad", "copy": "a", "open": "/x"}]}, "c3")),
        ai(call("show_buttons", {"buttons": [{"label": "Copy link", "copy": url},
                                             {"label": "Email it", "email": "Hi Maria", "subject": "SpaceMatch"}]}, "c4"),
           text="Here's Maria's link."),
        ai(text=""),
    ])
    view = await svc.ask(AGENT, "Send Seller Intake to Maria Lopez", None)
    assert view["pending"] == [] and store.actions == []
    assert hub_calls[0][1:4] == ("POST", "/forms/seller-intake/share", {"answers": {"fullName": "Maria Lopez"}})
    reply = view["messages"][-1]
    assert "✓ Make a Seller Intake link for Maria Lopez." in reply["steps"]
    assert reply["buttons"] == [{"label": "Copy link", "kind": "copy", "value": url},
                                {"label": "Email it", "kind": "email", "value": "Hi Maria", "subject": "SpaceMatch"}]
    assert any(isinstance(m, ToolMessage) and m.tool_call_id == "c3" and m.status == "error" for m in await history(svc, view["id"]))


async def test_coding_desk_approve_waits_for_confirm_and_preview_links_stay_out(hub_calls):
    """Approving puts code live: always a Confirm card. Signed preview links are never made in a chat."""
    svc, model, store = make([
        ai(call("load_skill", {"name": "coding-desk"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/coding/tasks/t1/preview-link", "body": {}, "summary": "Make a preview link."}, "c2"),
           call("api_action", {"method": "POST", "path": "/coding/tasks/t1/approve",
                               "body": {"heads": {"frontend": "abc"}},
                               "summary": "Approve task #12 Agent filter: it goes live on the real Hub in a few minutes."}, "c3")),
        ai(text="Approved. It goes live in a few minutes."),
    ])
    view = await svc.ask(STAFF, "Approve task 12", None)
    assert hub_calls == []
    assert [p["summary"] for p in view["pending"]] == ["Approve task #12 Agent filter: it goes live on the real Hub in a few minutes."]

    view = await svc.confirm(STAFF, view["id"])
    assert hub_calls == [("olive@spacematch.test", "POST", "/coding/tasks/t1/approve", {"heads": {"frontend": "abc"}})]
    refused = next(m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage) and m.tool_call_id == "c2")
    assert refused.status == "error" and "not available" in str(refused.content)


async def test_started_plan_is_followed_live_in_the_chat(hub_calls):
    """A plan started from the chat comes back as a `coding` item: the app shows its progress and the plan by itself."""
    svc, _, _ = make([
        ai(call("load_skill", {"name": "coding-desk"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/coding/plans",
                               "body": {"title": "Status tabs on Listings", "details": "Tabs ALL, ACTIVE, PENDING on My listings."},
                               "summary": "Ask the AI coder to plan: Status tabs on Listings."}, "c2")),
        ai(text="Planning has started. Its progress shows below."),
    ])
    view = await svc.ask(STAFF, "Add status tabs on the listings page", None)
    assert view["messages"][-1].get("coding") is None  # nothing started before Confirm
    view = await svc.confirm(STAFF, view["id"])
    assert view["messages"][-1]["coding"] == [{"kind": "plan", "session": "sesn_0123456789", "file": "plan-1797253050.md", "title": "Status tabs on Listings"}]


async def test_buttons_alone_are_not_an_answer(hub_calls):
    """show_buttons with no words yet: the buttons stay and the model goes on once to write the answer above them."""
    svc, model, store = make([
        ai(call("show_buttons", {"buttons": [{"label": "Open the desk", "open": "/admin-panel/coding"}]}, "c1")),
        ai(text="No open coding tasks right now."),
    ])
    view = await svc.ask(AGENT, "How many coding tasks are open?", None)
    reply = view["messages"][-1]
    assert reply["text"] == "No open coding tasks right now."
    assert reply["buttons"] == [{"label": "Open the desk", "kind": "open", "value": "/admin-panel/coding"}]
    nudge = next(m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage) and m.tool_call_id == "c1")
    assert nudge.status != "error" and "no words yet" in str(nudge.content)


async def test_memory_carries_across_chats(hub_calls):
    """remember saves a note; the next chat's question starts with it; forget removes it."""
    svc, model, store = make([
        ai(call("remember", {"note": "Prefers short answers with numbers first."}, "c1")),
        ai(text="Got it, I'll keep answers short."),
        ai(text="Sure."),
        ai(call("forget", {"note_id": "PLACEHOLDER"}, "c2")),
        ai(text="Forgotten."),
    ])
    first = await svc.ask(AGENT, "Always keep answers short", None)
    assert "Saved to memory" in first["messages"][-1]["steps"]
    note_id = store.memories[0]["id"]

    await svc.ask(AGENT, "What's new?", None)  # a new chat
    question = model.seen[2][-1]
    note = next(b["text"] for b in question.content if "your notes about this person" in b["text"])
    assert f"{note_id}: Prefers short answers" in note and "Always keep answers short" in note  # note + the earlier chat's title

    model.replies[0] = ai(call("forget", {"note_id": note_id}, "c2"))  # the id is only known now
    await svc.ask(AGENT, "Forget that", None)
    assert store.memories == []


def test_single_result_link_survives_trimming():
    """A signed file link is one long word: it must reach the model whole, or it can't hand the file over."""
    url = "https://storage.example/report.pdf?X-Sig=" + "a" * 600
    assert json.loads(api.compact({"status": "ready", "url": url}))["url"] == url
    assert json.loads(api.compact({"items": [{"url": url}]}))["items"][0]["url"] == "(long value omitted)"


def test_spacematch_cma_hands_over_the_pdf():
    body = load_all()[1]["cma"].body
    assert "/api/v1/cma-reports/{reportId}/pdf?view=1" in body
    ok = clean_buttons({"buttons": [{"label": "Open the PDF", "open": "/api/v1/cma-reports/abc/pdf?view=1"}]})
    assert isinstance(ok, list)


async def test_zero_means_no_limit(hub_calls, monkeypatch):
    from kohda import config

    svc, _, _ = make([ai(text="one"), ai(text="two")])
    monkeypatch.setattr(config.settings(), "daily_limit", 0)
    monkeypatch.setattr(config.settings(), "max_questions", 0)
    first = await svc.ask(AGENT, "first", None)
    again = await svc.ask(AGENT, "second", first["id"])
    assert again["messages"][-1]["text"] == "two"


class Typist(Script):
    """Writes its replies a few letters at a time, like the real model."""

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        from langchain_core.messages import AIMessageChunk
        from langchain_core.outputs import ChatGenerationChunk

        self.seen.append(messages)
        reply = self.replies.pop(0)
        text = reply.content
        for i in range(0, len(text), 4):
            yield ChatGenerationChunk(message=AIMessageChunk(content=[{"type": "text", "text": text[i:i + 4], "index": 0}]))
        if reply.tool_calls:
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[
                {"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": i} for i, c in enumerate(reply.tool_calls)]))


async def test_answers_stream_as_written(hub_calls):
    model = Typist(replies=[ai(call("load_skill", {"name": "listings"}, "c1"), text="Let me check."),
                            ai(call("api_read", {"path": "/listings"}, "c2")),
                            ai(text="You have 2 listings: 1 Main St and 2 Oak Ave.")], seen=[])
    svc = Service(build_graph(model, InMemorySaver()), MemoryStore())
    events: list[dict] = []
    view = await svc.ask(AGENT, "my listings?", None, None, events.append)
    words = [e["text"] for e in events if e["type"] == "text"]
    assert events[0] == {"type": "start"} and len(words) > 8
    assert "".join(words) == view["messages"][-1]["text"] == "Let me check.\n\nYou have 2 listings: 1 Main St and 2 Oak Ave."
    progress = [e["steps"] for e in events if e["type"] == "steps"]
    assert ["Checking Listings…"] in progress
    assert progress[-1] == view["messages"][-1]["steps"] == ["Checked Listings"]


def test_stream_over_http(hub_calls, monkeypatch):
    from kohda import config

    s = config.settings()
    monkeypatch.setattr(s, "database_url", "")
    with TestClient(create_app(lambda: Typist(replies=[ai(text="Hello there, Sam.")], seen=[]))) as client:
        headers = {"X-Kohda-Key": s.service_key, "Accept": "text/event-stream",
                   "X-Kohda-User": _b64({"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent"})}
        res = client.post("/ask", json={"text": "hi"}, headers=headers)
        assert res.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(e[6:]) for e in res.text.split("\n\n") if e.startswith("data: ")]
        assert events[-1]["type"] == "done" and events[-1]["thread"]["messages"][-1]["text"] == "Hello there, Sam."
        monkeypatch.setattr(s, "daily_limit", 1)  # refused before it starts: a normal error
        assert client.post("/ask", json={"text": "again"}, headers=headers).status_code == 429


async def test_knows_the_person_without_looking_up(hub_calls, hub_records):
    """Profile and own listings come with the first question, once, and again only after they change."""
    svc, model, _ = make([ai(text="475.1"), ai(text="One."), ai(text="Updated."), ai(text="Hi.")])

    def about_in(i: int) -> list[str]:
        return [b["text"] for b in model.seen[i][-1].content if b["text"].startswith("[What ")]

    view = await svc.ask(AGENT, "What's my license number?", None)
    [block] = about_in(0)
    assert "licenseNo: 475.1" in block and "id: L1; address: 1 Main St" in block
    assert "Other Rd" not in block and "999" not in block  # others' listings and unlisted fields stay out
    assert hub_calls == []  # no tool was needed

    await svc.ask(AGENT, "How many listings?", view["id"])
    assert about_in(1) == [] and len(hub_records["reads"]) == 2  # unchanged: not repeated, and not read again

    from kohda.about import forget_about

    hub_records["/users/me"]["phone"] = "312-555-0199"
    forget_about(AGENT)
    await svc.ask(AGENT, "And now?", view["id"])
    assert "312-555-0199" in about_in(2)[0]

    hub_records.pop("/users/me"), hub_records.pop("/listings/pick")  # the Hub isn't answering: the chat still works
    assert (await svc.ask(STAFF, "hi", None))["messages"][-1]["text"] == "Hi."


def test_claude_drops_thinking_from_older_instructions():
    """Chats saved before a prompt or skill change must keep working instead of failing with a 400."""
    from kohda.main import make_model

    payload = make_model()._get_request_payload([HumanMessage("hi")])
    assert payload["thinking"] == {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    assert "thinking-binding-controls-2026-08-01" in payload["betas"]


async def test_requests_only_append(hub_calls, hub_records):
    """Each request to Claude starts with exactly the one before it, so its thinking stays valid (and cached)."""
    from kohda.about import forget_about
    from kohda.main import make_model

    change = {"method": "PATCH", "path": "/users/me", "body": {"phone": "1"}, "summary": "Change your phone number."}
    svc, model, _ = make([
        ai(call("load_skill", {"name": "profile"}, "c1")), ai(call("api_action", change, "c2")), ai(text="Changed."),
        ai(call("api_action", change, "c3")), ai(call("api_action", change, "c4")),
        ai(call("show_buttons", {"buttons": [{"label": "Yes", "reply": "Yes"}]}, "c5"), text="Pick one"), ai(text="Done."),
    ])
    view = await svc.ask(AGENT, "change my phone", None)
    await svc.confirm(AGENT, view["id"])
    hub_records["/users/me"]["phone"] = "1"
    forget_about(AGENT)
    await svc.ask(AGENT, "again", view["id"])
    await svc.cancel(AGENT, view["id"])
    await svc.ask(AGENT, "once more", view["id"])
    await svc.ask(AGENT, "something else", view["id"])  # the waiting change expires
    await svc.ask(AGENT, "Yes", view["id"])

    claude = make_model()

    def blocks(messages: list) -> list[str]:  # as sent: turns split into their blocks (same-role turns are merged)
        sent = claude._get_request_payload(messages)
        return [json.dumps(sent["system"])] + [
            json.dumps([m["role"], b]) for m in sent["messages"]
            for b in (m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}])]

    assert len(model.seen) == 7
    for before, after in zip(model.seen, model.seen[1:]):
        assert blocks(after)[: len(blocks(before))] == blocks(before)


def test_long_lists_are_not_cut_short():
    assert len(json.loads(api.compact({"items": [{"id": i} for i in range(90)]}))["items"]) == 90


# ---------------------------------------------------------------- the admin's settings and web search


def rules(**changes) -> dict:
    return {"limitsOn": False, "messagesPerDay": None, "chatsPerDay": None, "messagesPerChat": None,
            "webSearch": True, "searchesPerQuestion": 3, "searchesPerDay": None, **changes}


class Tooled(Script):
    """Also records the tools each request was given."""

    given: list[Any] = []
    containers: list[Any] = []

    def bind_tools(self, tools, **kwargs):
        self.given.append(tools)
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.containers.append(kwargs.get("container"))
        return super()._generate(messages, stop, run_manager, **kwargs)


def tool(given: list[Any], name: str) -> dict | None:
    return next((t for t in given if isinstance(t, dict) and t.get("name") == name), None)


def tooled(replies: list[Any]) -> tuple[Service, Tooled, MemoryStore]:
    model, store = Tooled(replies=replies, seen=[], given=[], containers=[]), MemoryStore()
    return Service(build_graph(model, InMemorySaver()), store), model, store


def searched(*ids: str, words: list[dict] | None = None, stop: str = "end_turn") -> AIMessage:
    content: list[Any] = []
    for i in ids:
        content += [{"type": "server_tool_use", "id": i, "name": "web_search", "input": {"query": "mortgage rates"}},
                    {"type": "web_search_tool_result", "tool_use_id": i, "content": [
                        {"type": "web_search_result", "url": "https://rates.example/a", "title": "Rates", "encrypted_content": "x"}]}]
    return AIMessage(content=content + (words or []), response_metadata={"stop_reason": stop})


def cited(text: str, url: str = "https://rates.example/a") -> dict:
    return {"type": "text", "text": text, "citations": [
        {"type": "web_search_result_location", "url": url, "title": "Rates today", "cited_text": text, "encrypted_index": "e"}]}


async def test_saved_limits_win_over_the_environment(hub_calls):
    svc, _, store = make([ai(text=str(i)) for i in range(6)])
    await store.save_rules(rules(limitsOn=True, messagesPerDay=4, chatsPerDay=2, messagesPerChat=2), "Olive")
    first = await svc.ask(AGENT, "one", None)
    await svc.ask(AGENT, "two", first["id"])
    with pytest.raises(KohdaError) as full:
        await svc.ask(AGENT, "three", first["id"])
    assert full.value.code == "thread_full"
    second = await svc.ask(AGENT, "new chat", None)
    await svc.delete(AGENT, second["id"], svc.graph.checkpointer)  # deleting one doesn't give it back
    with pytest.raises(KohdaError) as chats:
        await svc.ask(AGENT, "another chat", None)
    assert (chats.value.status, chats.value.code) == (429, "chat_limit")
    assert (await svc.status(AGENT))["dailyLimit"] == 4
    await store.save_rules(rules(limitsOn=False, messagesPerDay=1, chatsPerDay=1), "Olive")  # switched off: numbers don't count
    assert (await svc.ask(AGENT, "another chat", None))["messages"][-1]["text"]
    assert (await svc.status(AGENT))["dailyLimit"] == 0


async def test_web_search_answer_sources_and_count(hub_calls):
    words = [{"type": "text", "text": "Rates are "}, cited("about 6.1%"), {"type": "text", "text": " this week"},
             cited(", a bit lower", "https://other.example/b"), {"type": "text", "text": "."}]
    svc, model, store = tooled([searched("s1", stop="pause_turn"), searched("s2", words=words)])
    view = await svc.ask(AGENT, "what are mortgage rates?", None)
    reply = view["messages"][-1]
    assert reply["text"] == "Rates are about 6.1% this week, a bit lower."  # paused, went on by itself
    assert reply["steps"] == ["Searched the web"]
    assert [s["url"] for s in reply["sources"]] == ["https://rates.example/a", "https://other.example/b"]
    assert tool(model.given[0], "web_search") == {"type": "web_search_20260318", "name": "web_search", "max_uses": 3, "user_location": {
        "type": "approximate", "city": "Chicago", "region": "Illinois", "country": "US", "timezone": "America/Chicago"}}
    assert tool(model.given[0], "web_fetch") == {
        "type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 3, "max_content_tokens": 25_000,
        "citations": {"enabled": True}, "url_sources": {"client_tool_results": {"type": "none"}}}
    assert "You can search the web" in model.seen[0][0].content and "can't search the web" not in model.seen[0][0].content
    usage = await svc.usage(1)
    assert usage["totals"]["searches"] == 2 and usage["people"][0]["cost"] > 0.02


async def test_web_search_off_and_daily_cap(hub_calls):
    svc, model, store = tooled([searched("s1", "s2", words=[cited("Six percent.")]), ai(text="ok"), ai(text="ok"), ai(text="ok")])
    await store.save_rules(rules(searchesPerDay=3), "Olive")
    view = await svc.ask(AGENT, "rates?", None)
    await svc.ask(AGENT, "and now?", view["id"])
    assert tool(model.given[1], "web_search")["max_uses"] == 1  # what is left of the day's 3
    assert "web_search_tool_result" in str(model.seen[1])
    await store.save_rules(rules(webSearch=False, webFetch=False), "Olive")
    await svc.ask(AGENT, "and now?", view["id"])
    assert all(t["name"] != "web_search" for t in model.given[2])
    sent = model.seen[2]
    assert "can't search the web" in sent[0].content and "{" + "web}" not in sent[0].content and "{no web}" not in sent[0].content
    assert "Six percent." in str(sent) and "server_tool_use" not in str(sent) and "encrypted" not in str(sent)
    assert_valid_history(sent[1:])


async def test_answers_without_the_web_when_anthropic_refuses_it(hub_calls):
    import anthropic
    import httpx

    class Refuses(Tooled):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if tool(self.given[-1], "web_search"):
                raise anthropic.BadRequestError("Web search is not enabled for this organization", body=None,
                                                response=httpx.Response(400, request=httpx.Request("POST", "https://x.test")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    model = Refuses(replies=[ai(text="From what I know.")], seen=[], given=[], containers=[])
    view = await Service(build_graph(model, InMemorySaver()), MemoryStore()).ask(AGENT, "rates?", None)
    assert view["messages"][-1]["text"] == "From what I know."


def test_settings_over_http():
    with TestClient(create_app(model_factory=lambda: Script(replies=[], seen=[]))) as http:
        def headers(role):
            return {"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64({"id": "u1", "name": "Olive", "email": "o@spacematch.test", "role": role})}

        assert http.get("/admin/settings", headers=headers("agent")).status_code == 403
        assert http.put("/admin/settings", json=rules(), headers=headers("ops")).status_code == 403
        before = http.get("/admin/settings", headers=headers("admin")).json()
        assert before["updatedBy"] is None and before["webSearch"] is True
        saved = http.put("/admin/settings", json=rules(limitsOn=True, messagesPerDay=5), headers=headers("admin")).json()
        assert saved["messagesPerDay"] == 5 and saved["updatedBy"] == "Olive"
        assert http.get("/status", headers=headers("agent")).json()["dailyLimit"] == 5
        for bad in ({"messagesPerDay": 0}, {"searchesPerQuestion": 50}, {"limitsOn": "yes"}, {"surprise": 1},
                    {"sitesMode": "only"}, {"sites": ["https://zillow.com"]}, {"sites": ["*.zillow.com"]},
                    {"sitesMode": "block", "sites": ["a.com", "a.com"]}, {"fetchesPerQuestion": 0}):
            assert http.put("/admin/settings", json=rules(**bad), headers=headers("admin")).status_code == 422


async def test_site_lists_fetch_only_and_fetch_refused(hub_calls):
    svc, model, store = tooled([ai(text="a"), ai(text="b"), ai(text="c")])
    await store.save_rules(rules(sitesMode="only", sites=["freddiemac.com", "chicago.gov"]), "Olive")
    view = await svc.ask(AGENT, "rates?", None)
    assert tool(model.given[0], "web_search")["allowed_domains"] == ["freddiemac.com", "chicago.gov"]
    assert tool(model.given[0], "web_fetch")["allowed_domains"] == ["freddiemac.com", "chicago.gov"]
    assert "blocked_domains" not in tool(model.given[0], "web_search")
    prompt = model.seen[0][0].content
    assert "You can search the web" in prompt and "read a whole web page" in prompt and "can't search the web" not in prompt

    await store.save_rules(rules(webSearch=False, sitesMode="block", sites=["badsite.com"]), "Olive")
    await svc.ask(AGENT, "read https://example.com/a", view["id"])
    assert tool(model.given[1], "web_search") is None and tool(model.given[1], "web_fetch")["blocked_domains"] == ["badsite.com"]
    prompt = model.seen[1][0].content
    assert "can't search the web, but you can read a web page" in prompt and "You can search the web" not in prompt

    await store.save_rules(rules(webSearch=False, webFetch=False), "Olive")
    await svc.ask(AGENT, "and?", view["id"])
    assert model.given[2][-1].get("name") not in ("web_search", "web_fetch")
    assert "You can't search the web." in model.seen[2][0].content


async def test_answers_without_fetch_when_anthropic_refuses_only_that(hub_calls):
    import anthropic
    import httpx

    class Refuses(Tooled):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if tool(self.given[-1], "web_fetch"):
                raise anthropic.BadRequestError("web fetch is not enabled", body=None,
                                                response=httpx.Response(400, request=httpx.Request("POST", "https://x.test")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    model = Refuses(replies=[ai(text="Searched only.")], seen=[], given=[], containers=[])
    view = await Service(build_graph(model, InMemorySaver()), MemoryStore()).ask(AGENT, "rates?", None)
    assert view["messages"][-1]["text"] == "Searched only."
    assert tool(model.given[-1], "web_search") and not tool(model.given[-1], "web_fetch")


def filtered(cid: str, expires: str, words: str) -> AIMessage:
    """A search run by the filtering code: its blocks carry a caller, and the reply names the container."""
    caller = {"type": "code_execution_20260120", "tool_id": f"{cid}-code"}
    content = [
        {"type": "server_tool_use", "id": f"{cid}-code", "name": "code_execution", "input": {"code": "search()"}},
        {"type": "server_tool_use", "id": cid, "name": "web_search", "input": {"query": "rates"}, "caller": caller},
        {"type": "web_search_tool_result", "tool_use_id": cid, "caller": caller, "content": [
            {"type": "web_search_result", "url": "https://rates.example/a", "title": "Rates", "encrypted_content": "x"}]},
        {"type": "code_execution_tool_result", "tool_use_id": f"{cid}-code", "content": {"type": "code_execution_result", "stdout": "6.1%"}},
        cited(words),
    ]
    return AIMessage(content=content, response_metadata={"stop_reason": "end_turn", "container": {"id": f"ctr-{cid}", "expires_at": expires}})


async def test_filtering_container_goes_back_while_it_lives(hub_calls):
    from datetime import UTC, datetime, timedelta

    later = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    svc, model, _ = tooled([filtered("s1", later, "Six percent."), ai(text="ok")])
    view = await svc.ask(AGENT, "rates?", None)
    assert model.containers[0] is None
    assert view["messages"][-1]["steps"] == ["Searched the web"] and view["messages"][-1]["sources"]
    await svc.ask(AGENT, "and now?", view["id"])
    assert model.containers[1] == "ctr-s1"
    assert "code_execution_tool_result" in str(model.seen[1]) and "encrypted_content" in str(model.seen[1])
    assert_valid_history(model.seen[1][1:])


async def test_expired_container_leaves_earlier_findings_out(hub_calls):
    from datetime import UTC, datetime, timedelta

    gone = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    svc, model, _ = tooled([filtered("s1", gone, "Six percent."), ai(text="ok")])
    view = await svc.ask(AGENT, "rates?", None)
    await svc.ask(AGENT, "and now?", view["id"])
    sent = model.seen[1]
    assert model.containers[1] is None
    assert "Six percent." in str(sent) and "server_tool_use" not in str(sent) and "encrypted" not in str(sent)
    assert "code_execution" not in str(sent)
    assert_valid_history(sent[1:])
    # The chat still shows what was found.
    assert (await svc.thread(AGENT, view["id"]))["messages"][1]["sources"]


async def test_reading_a_page_shows_as_a_step(hub_calls):
    page = AIMessage(content=[
        {"type": "server_tool_use", "id": "f1", "name": "web_fetch", "input": {"url": "https://example.com/a"}},
        {"type": "web_fetch_tool_result", "tool_use_id": "f1", "content": {
            "type": "web_fetch_result", "url": "https://example.com/a", "content": {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "Hi"}}}},
        {"type": "text", "text": "The page says hi."},
    ], response_metadata={"stop_reason": "end_turn"})
    svc, _, _ = tooled([page])
    view = await svc.ask(AGENT, "read https://example.com/a", None)
    assert view["messages"][-1]["steps"] == ["Read a web page"]


async def test_filtered_search_without_citations_lists_what_it_searched(hub_calls):
    """Filtered search can't cite (the code read the results): the reply lists the top pages found, one per site."""
    caller = {"type": "code_execution_20260120", "tool_id": "code1"}

    def results(*urls: str) -> list[dict]:
        return [{"type": "web_search_result", "url": u, "title": f"Page {i}", "encrypted_content": "x"} for i, u in enumerate(urls)]

    reply = AIMessage(content=[
        {"type": "server_tool_use", "id": "code1", "name": "code_execution", "input": {"code": "search()"}},
        {"type": "web_search_tool_result", "tool_use_id": "s1", "caller": caller,
         "content": results("https://a.example/1", "https://www.b.example/1", "https://a.example/2")},
        {"type": "web_search_tool_result", "tool_use_id": "s2", "caller": caller, "content": results("https://b.example/2", "https://c.example/1")},
        {"type": "text", "text": "Rates are about 6.1%.", "citations": None},
    ], response_metadata={"stop_reason": "end_turn"})
    svc, _, _ = tooled([reply, searched("s3", words=[cited("Six percent.")])])
    view = await svc.ask(AGENT, "rates?", None)
    shown = view["messages"][-1]
    assert shown["sourcesSearched"] is True
    assert [s["url"] for s in shown["sources"]] == ["https://a.example/1", "https://b.example/2", "https://c.example/1"]
    view = await svc.ask(AGENT, "again?", view["id"])  # cited answers keep their citations, not marked as searched
    assert "sourcesSearched" not in view["messages"][-1] and view["messages"][-1]["sources"][0]["url"] == "https://rates.example/a"


# ---------------------------------------------------------------- images


def png(width: int, height: int, color: str = "red") -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, "PNG")
    return out.getvalue()


def test_images_are_fitted_for_claude():
    import io

    from PIL import Image

    from kohda import images

    small = png(40, 30)
    assert images.fit(small, "image/png") == (small, "image/png")  # already fine: sent as it is
    data, mime = images.fit(png(4000, 1000), "image/png")
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (1568, 392)
    tiff = io.BytesIO()
    Image.new("RGB", (10, 10)).save(tiff, "TIFF")
    assert images.fit(tiff.getvalue(), "image/tiff")[1] == "image/jpeg"  # a format Claude doesn't read: converted
    assert images.fit(b"not an image", "image/png") is None


@pytest.fixture
def anthropic_files(monkeypatch):
    from kohda import images

    files: dict[str, Any] = {"uploaded": [], "deleted": [], "fetched": []}

    async def get_bytes(caller, path, max_bytes, timeout=30.0):
        files["fetched"].append(path)
        return (png(2000, 2000), "image/png") if "Abcdefghij1" in path else None

    async def upload(name, data, mime):
        files["uploaded"].append((name, mime, len(data)))
        return f"file_{len(files['uploaded'])}"

    async def forget(ids):
        files["deleted"] += ids

    monkeypatch.setattr(api, "get_bytes", get_bytes)
    monkeypatch.setattr(images, "upload", upload)
    monkeypatch.setattr(images, "forget", forget)
    return files


async def test_attached_images_are_shown_to_claude(hub_calls, anthropic_files):
    svc, model, _ = make([ai(text="A red square."), ai(text="ok")])
    attachments = [{"id": "up:Abcdefghij1", "name": "ball.png", "mimeType": "image/png", "size": 9000},
                   {"id": "up:Missingxyz1", "name": "gone.jpg", "mimeType": "image/jpeg"},
                   {"id": "up:Videoclip01", "name": "tour.mp4", "mimeType": "video/mp4"}]
    view = await svc.ask(AGENT, "what is this?", None, attachments)
    question = model.seen[0][-1].content
    assert {"type": "image", "source": {"type": "file", "file_id": "file_1"}} in question
    assert any("gone.jpg: couldn't be shown" in b.get("text", "") for b in question)
    assert anthropic_files["uploaded"] == [("ball.png", "image/jpeg", anthropic_files["uploaded"][0][2])]  # 2000px: made smaller
    assert anthropic_files["fetched"] == ["/assistant/uploads/Abcdefghij1/content", "/assistant/uploads/Missingxyz1/content"]
    files = view["messages"][0]["files"]
    assert files[0] == {"name": "ball.png", "mimeType": "image/png", "id": "up:Abcdefghij1"} and "id" not in files[2]
    await svc.ask(AGENT, "and now?", view["id"])
    assert {"type": "image", "source": {"type": "file", "file_id": "file_1"}} in model.seen[1][-3].content  # sent again as it was
    await svc.delete(AGENT, view["id"], svc.graph.checkpointer)
    assert anthropic_files["deleted"] == ["file_1"]


async def test_an_edited_image_shows_under_the_reply(hub_calls, anthropic_files, monkeypatch):
    made = {"id": "up:Newimage001", "name": "ball-edited.png", "mimeType": "image/png", "size": 1200, "image": True}

    async def fake(caller, method, path, body=None):
        hub_calls.append((method, path, body))
        return True, json.dumps(made)

    monkeypatch.setattr(api, "call", fake)
    edit = {"method": "POST", "path": "/assistant/images", "body": {"prompt": "Make the ball red.", "upload": "up:Abcdefghij1"},
            "summary": "Edit ball.png: make the ball red"}
    svc, _, _ = make([ai(call("load_skill", {"name": "images"}, "c1")), ai(call("api_action", edit, "c2")), ai(text="Here it is.")])
    view = await svc.ask(AGENT, "make the ball red", None, [{"id": "up:Abcdefghij1", "name": "ball.png", "mimeType": "image/png"}])
    assert view["pending"] and "images" not in view["messages"][-1]  # waits for Confirm (it costs money)
    view = await svc.confirm(AGENT, view["id"])
    assert view["messages"][-1]["images"] == [{"id": "up:Newimage001", "name": "ball-edited.png", "mimeType": "image/png"}]
    assert ("POST", "/assistant/images", edit["body"]) in hub_calls


def test_key_status_over_http():
    with TestClient(create_app(model_factory=lambda: Script(replies=[], seen=[]))) as http:
        def headers(role):
            return {"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64({"id": "u1", "name": "Olive", "email": "o@spacematch.test", "role": role})}

        assert http.get("/admin/keys", headers=headers("agent")).status_code == 403
        res = http.get("/admin/keys?days=16", headers=headers("admin"))
        assert res.status_code == 200
        body = res.json()
        assert body["anthropic"] == {**body["anthropic"], "set": True, "last4": "-key"}  # KOHDA_ANTHROPIC_API_KEY=test-not-a-key
        assert "test-not-a-key" not in res.text  # never the whole key
        assert body["voyage"]["tokens"] == 0 and body["voyage"]["costUsd"] == 0
        assert {"model", "costUsd"} <= set(body["anthropic"]) and {"set", "last4", "model", "enabled"} <= set(body["voyage"])


async def test_chosen_languages_reach_the_instructions(hub_calls):
    """Languages chosen in the Hub end the system prompt; English only (the default) adds nothing."""
    from dataclasses import replace

    svc, model, _ = make([ai(text="Hola"), ai(text="Hi")])
    await svc.ask(replace(AGENT, languages=("es", "en")), "hola", None)
    rule = model.seen[0][0].content
    assert "# This person's languages" in rule and "Spanish (main), English" in rule and "Answer in Spanish by default" in rule
    assert "They didn't choose English" not in rule
    await svc.ask(AGENT, "hi", None)
    assert "# This person's languages" not in model.seen[1][0].content


def test_language_rule_and_header_parsing():
    from kohda.skills import clean_languages, language_rule

    assert clean_languages(["UR", "ur", "xx", 5]) == ("ur",)
    assert clean_languages(None) == ("en",) and clean_languages("es") == ("en",) and clean_languages([]) == ("en",)
    assert language_rule(("en",)) == ""
    only_urdu = language_rule(("ur",))
    assert "Urdu (main)" in only_urdu and "still answer in Urdu" in only_urdu and "Urdu letters" in only_urdu

    app = create_app(model_factory=lambda: Script(replies=[], seen=[]))
    user = {"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent", "languages": ["es", "bogus"]}
    with TestClient(app) as http:  # an odd languages value never blocks the person
        assert http.get("/status", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64(user)}).status_code == 200
        assert http.get("/status", headers={"X-Kohda-Key": "svc-test", "X-Kohda-User": _b64({**user, "languages": "nope"})}).status_code == 200
