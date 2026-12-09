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
from kohda.agent import OKAY, build_graph
from kohda.api import Caller
from kohda.main import create_app
from kohda.service import KohdaError, Service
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
    note = next(b["text"] for b in question.content if "Your notes about this person" in b["text"])
    assert f"{note_id}: Prefers short answers" in note and "Always keep answers short" in note  # note + the earlier chat's title

    model.replies[0] = ai(call("forget", {"note_id": note_id}, "c2"))  # the id is only known now
    await svc.ask(AGENT, "Forget that", None)
    assert store.memories == []
