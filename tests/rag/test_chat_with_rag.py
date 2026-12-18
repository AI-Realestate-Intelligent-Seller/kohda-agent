"""The chat with RAG on, and with it off."""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from rag_support import AGENT_A, HELP, needs_db, src

from kohda.hub import client as hub_api
from kohda.rag import runtime
from kohda.rag.config import rag_settings


@needs_db()
async def test_chat_uses_knowledge_and_keeps_confirm(env, monkeypatch):
    from fakes import Script, ai, call

    from kohda.chat.service import ChatService
    from kohda.graph.builder import build_graph
    from kohda.storage.store import MemoryStore

    r = env["rag"]
    await r.indexer.ingest("spacematch", await src(r, "docs"), HELP)

    async def no_hub(*a, **k):
        return None

    monkeypatch.setattr(hub_api, "get_json", no_hub)
    made = []

    async def fake_call(caller, method, path, body=None):
        made.append((method, path))
        return True, json.dumps({"ok": True})

    monkeypatch.setattr(hub_api, "call", fake_call)
    replies = [
        ai(call("search_knowledge", {"query": "comparable selection"}, "k1")),
        ai(call("search_knowledge", {"query": "comparable selection"}, "k2")),  # a repeat is refused
        AIMessage(content="Open Price a home and press Request CMA [S1]. Comparables are similar nearby sold homes [S2]."),
        ai(call("load_skill", {"name": "profile"}, "s1")),
        ai(call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"bio": "New bio"}, "summary": "Update your bio to 'New bio'."}, "a1")),
    ]
    model = Script(replies=replies, seen=[])
    store = MemoryStore()
    svc = ChatService(build_graph(model, InMemorySaver()), store)
    thread = await svc.ask(AGENT_A, "How do I request a CMA?", None)
    sent = model.seen[0]
    question = [m for m in sent if isinstance(m, HumanMessage)][-1]
    assert any("Reference material" in b.get("text", "") for b in question.content if isinstance(b, dict))  # auto retrieval ran
    tool_msgs = [m for m in model.seen[2] if isinstance(m, ToolMessage)]
    assert "already ran" in tool_msgs[-1].content
    reply = thread["messages"][-1]
    assert "Searched Hub knowledge" in reply["steps"]
    assert reply["references"] and reply["references"][0]["n"] == 1
    assert all("url" not in ref or ref["url"].startswith("/") for ref in reply["references"])
    # Approval workflow unchanged with RAG on: the change waits for Confirm.
    thread = await svc.ask(AGENT_A, "Change my bio to New bio", thread["id"])
    assert thread["pending"] and made == []
    usage = await store.usage(1)
    assert usage[0]["retrievals"] >= 1


@needs_db()
async def test_greeting_does_no_retrieval(env, monkeypatch):
    from fakes import Script

    from kohda.chat.service import ChatService
    from kohda.graph.builder import build_graph
    from kohda.storage.store import MemoryStore

    async def no_hub(*a, **k):
        return None

    monkeypatch.setattr(hub_api, "get_json", no_hub)
    model = Script(replies=[AIMessage(content="Hi Ann!")], seen=[])
    svc = ChatService(build_graph(model, InMemorySaver()), MemoryStore())
    before = len(env["embedder"].calls)
    thread = await svc.ask(AGENT_A, "hi", None)
    assert len(env["embedder"].calls) == before and "references" not in thread["messages"][-1]


async def test_rag_off_changes_nothing(monkeypatch):
    monkeypatch.setenv("RAG_ENABLED", "false")
    rag_settings.cache_clear()
    assert await runtime.start(object()) is None and runtime.rag() is None
    from fakes import Script

    from kohda.graph.builder import build_graph

    model = Script(replies=[], seen=[])
    graph = build_graph(model, InMemorySaver())
    assert graph is not None
    from kohda.agent_folder.skills import system_prompt

    assert "search_knowledge" not in system_prompt(False)
    rag_settings.cache_clear()
