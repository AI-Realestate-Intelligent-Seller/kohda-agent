"""Stand-ins for tests: scripted Claude models, the test people, and helpers to build and read chats. No network."""

from __future__ import annotations

import base64
import json
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.service import ChatService
from kohda.core.caller import Caller
from kohda.graph.builder import build_graph
from kohda.storage.store import MemoryStore

AGENT = Caller(id="u1", name="Sam Agent", email="sam@spacematch.test", role="agent", headers={"cookie": "sid=abc"})
STAFF = Caller(id="u2", name="Olive Ops", email="olive@spacematch.test", role="ops", headers={"cookie": "sid=def"})


class Script(BaseChatModel):
    """Replies with the next scripted AIMessage; records what it was sent."""

    replies: list[Any] = []
    seen: list[Any] = []
    bound: list[list[str]] = []  # the tool names offered, per call

    @property
    def _llm_type(self) -> str:
        return "script"

    def bind_tools(self, tools, **kwargs):
        self.bound.append([t.get("name", "") if isinstance(t, dict) else str(t) for t in tools])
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


def make(replies: list[AIMessage]) -> tuple[ChatService, Script, MemoryStore]:
    model = Script(replies=replies, seen=[])
    store = MemoryStore()
    return ChatService(build_graph(model, InMemorySaver()), store), model, store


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


async def history(svc: ChatService, thread_id: str) -> list:
    state = await svc.graph.aget_state(svc._cfg(thread_id))
    return state.values["messages"]


def b64(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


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


def tooled(replies: list[Any]) -> tuple[ChatService, Tooled, MemoryStore]:
    model, store = Tooled(replies=replies, seen=[], given=[], containers=[]), MemoryStore()
    return ChatService(build_graph(model, InMemorySaver()), store), model, store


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
