"""Anthropic's web search and web fetch (they run on Anthropic's side within a model call), and how their
blocks are kept or trimmed when the history is sent back."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage

from kohda.agent_folder.skills import agent as profile
from kohda.graph.history import last_question

SEARCH_TOOL = "web_search_20260318"
FETCH_TOOL = "web_fetch_20260318"
FETCH_TOKENS = 25_000  # at most this much of one page is read (cost), about 60 pages of a book


def sites_of(sites: tuple[str, list[str]]) -> dict[str, list[str]]:
    """The admin's site list: only these (allowed_domains) or never these (blocked_domains). Anthropic takes one or the other."""
    mode, domains = sites
    return {"allowed_domains" if mode == "only" else "blocked_domains": list(domains)} if mode in ("only", "block") and domains else {}


def web_search(searches: int, sites: tuple[str, list[str]] = ("any", [])) -> dict[str, Any]:
    """Anthropic's web search: at most this many per question, focused on where the business is."""
    a = profile()
    where = {"user_location": {"type": "approximate", **a.location, "timezone": a.timezone}} if a.location else {}
    return {"type": SEARCH_TOOL, "name": "web_search", "max_uses": searches, **where, **sites_of(sites)}


def web_fetch(fetches: int, sites: tuple[str, list[str]] = ("any", [])) -> dict[str, Any]:
    """Anthropic's web fetch: reads a whole page. Only links the person wrote or the web search found, never links in
    what the app returned (a lead's message can't make Kohda open a page)."""
    return {"type": FETCH_TOOL, "name": "web_fetch", "max_uses": fetches, "max_content_tokens": FETCH_TOKENS,
            "citations": {"enabled": True}, "url_sources": {"client_tool_results": {"type": "none"}}, **sites_of(sites)}


SERVER_RESULT = re.compile(r"^(?!tool_result$)[a-z_]+_tool_result$")  # web_search_, web_fetch_, code_execution_… results


def server_block(b: Any) -> bool:
    """A block from a tool Anthropic ran (search, fetch, the code that filters them), not one of Kohda's own tools."""
    return isinstance(b, dict) and (b.get("type") == "server_tool_use" or bool(SERVER_RESULT.match(str(b.get("type") or ""))))


WEB_RESULTS = ("web_search_tool_result", "web_fetch_tool_result")


def web_block(b: Any) -> bool:
    """A search or fetch block (not code): left out when web is off but the sandbox is on."""
    return isinstance(b, dict) and (b.get("type") in WEB_RESULTS or (b.get("type") == "server_tool_use" and b.get("name") in ("web_search", "web_fetch")))


def ran_code(b: Any) -> bool:
    """Part of the filtering code's work: it needs that code's container to be sent back."""
    if not isinstance(b, dict):
        return False
    caller = b.get("caller")
    return ("code_execution" in str(b.get("type") or "") or (b.get("type") == "server_tool_use" and b.get("name") not in ("web_search", "web_fetch"))
            or (isinstance(caller, dict) and caller.get("type") not in (None, "direct")))


def container_of(messages: list[AnyMessage], since: int = 0) -> tuple[str | None, datetime | None]:
    """The newest container Anthropic gave (id, expiry), from message index `since` on."""
    for m in reversed(messages[since:]):
        c = m.response_metadata.get("container") if isinstance(m, AIMessage) else None
        if isinstance(c, dict) and c.get("id"):
            at = c.get("expires_at")
            try:
                expires = at if isinstance(at, datetime) else datetime.fromisoformat(str(at)) if at else None
            except ValueError:
                expires = None
            return str(c["id"]), (expires.replace(tzinfo=expires.tzinfo or UTC) if expires else None)
    return None, None


def searches_in(message: AIMessage) -> int:
    """Web searches that worked (a failed one has an error object instead of results, and isn't billed)."""
    blocks = message.content if isinstance(message.content, list) else []
    return sum(1 for b in blocks if isinstance(b, dict) and b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list))


def fetches_in(message: AIMessage) -> int:
    """Pages read (a failed fetch has an error object instead of the page)."""
    blocks = message.content if isinstance(message.content, list) else []
    return sum(1 for b in blocks if isinstance(b, dict) and b.get("type") == "web_fetch_tool_result"
               and isinstance(b.get("content"), dict) and b["content"].get("type") != "web_fetch_tool_result_error")


def for_model(messages: list[AnyMessage], web: bool, old_web: bool = True, code: bool = False) -> list[AnyMessage]:
    """The history to send. Search, fetch and sandbox blocks go back as they came, so Claude can still cite them, except
    calls never finished (the turn was stopped). With web and the sandbox off (or `old_web` False: earlier questions'
    container has expired, see answer()) what was found or run is left out there and only the words stay; with only
    the sandbox on, the search and fetch parts are left out. Requests otherwise only grow at the end (thinking and the
    prompt cache stay valid)."""
    asked = last_question(messages)
    out: list[AnyMessage] = []
    for i, m in enumerate(messages):
        if not isinstance(m, AIMessage) or not isinstance(m.content, list):
            out.append(m)
            continue
        found = {b.get("tool_use_id") for b in m.content if server_block(b) and b.get("type") != "server_tool_use"}
        words_only = not (web or code) or (i < asked and not old_web)
        no_web = words_only or not web
        kept = [b for b in m.content if not server_block(b)
                or not (words_only or (not web and web_block(b)) or (b.get("type") == "server_tool_use" and i < asked and b.get("id") not in found))]
        if no_web:
            kept = [{k: v for k, v in b.items() if k != "citations"} if isinstance(b, dict) else b for b in kept]
        if kept or m.tool_calls:
            out.append(m if kept == m.content else m.model_copy(update={"content": kept}))
    return out
