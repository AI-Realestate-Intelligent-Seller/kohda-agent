"""Kohda's LangGraph agent.

    START → agent ──(tool calls)──▶ tools ──▶ agent … ──(answer)──▶ END
                                      │
                                      └─ a change was proposed: interrupt() and wait for Confirm / Cancel

Four tools, the same for everyone (so the prompt cache stays warm):
  load_skill(name)                       read a skills/*.md file; unlocks the endpoints it lists
  api_read(path)                         GET from the app's API as the person
  api_action(method, path, body, summary) a change; runs only after the person taps Confirm
                                          (or at once, for the few harmless ones AGENT.md lists under 'instant')
  show_buttons(buttons)                  tappable choices and links under the reply
  remember(note) / forget(note_id)       notes about the person kept across chats (see service.memory_note)
and, when the admin allows them (rules.py), Anthropic's own web search and web fetch (read a page), which run on their
side within a model call. Both filter what they find with code in a short-lived Anthropic container (see answer()).
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, TypedDict

import anthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from . import api
from .api import Caller
from .rag import runtime as rag_runtime
from .rag.config import rag_settings
from .rag.summarize import compress
from .skills import agent as profile
from .skills import check, language_rule, skill, system_prompt
from .store import Proposal, Store

log = logging.getLogger("kohda")

CANCELLED = "Not done: the person tapped Cancel. Nothing was changed."
EXPIRED = "Not done: the person asked something else instead of confirming. Nothing was changed."
SKIPPED = "Not run: the person didn't confirm the change proposed with it."
OKAY = "Okay, I didn't change anything."

BUTTON_KINDS = ("reply", "open", "copy", "text", "email")


def clean_buttons(args: dict) -> list[dict] | str:
    """show_buttons input → the buttons the app draws, or an error to send back to the model."""
    raw = args.get("buttons")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        return "buttons must be a list of 1 to 12 buttons."
    out = []
    for b in raw:
        if not isinstance(b, dict):
            return "Each button is an object."
        label = " ".join(str(b.get("label", "")).split())
        kinds = [k for k in BUTTON_KINDS if isinstance(b.get(k), str) and b[k].strip()]
        if not 1 <= len(label) <= 60 or len(kinds) != 1:
            return "Each button needs a label (1-60 characters) and exactly one of: " + ", ".join(BUTTON_KINDS) + "."
        kind, value = kinds[0], b[kinds[0]].strip()
        if len(value) > 2000:
            return f"The {kind} value of '{label}' is too long."
        if kind == "open" and not (value.startswith("/") and not value.startswith("//") or value.startswith("https://")):
            return "open takes a page path starting with / or an https:// link."
        button = {"label": label, "kind": kind, "value": value}
        if kind == "email" and isinstance(b.get("subject"), str):
            button["subject"] = b["subject"].strip()[:150]
        out.append(button)
    return out


def tools_for(a: Any) -> list[dict[str, Any]]:
    """The four tools, worded for this agent's app. The same for everyone, so the prompt cache stays warm."""
    app, App, prefix = a.app, a.App, a.api_prefix or "the API root"
    return [
        {
            "name": "load_skill",
            "description": f"Read the guide for one area of {app} (from 'Skills you can load'). It explains how the area "
            "works and lists the exact API calls you may make there, with their inputs. Load it before calling api_read "
            "or api_action in that area. Loaded guides stay available for the rest of the conversation.",
            "input_schema": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Skill name from 'Skills you can load'"}},
                "required": ["name"],
            },
        },
        {
            "name": "api_read",
            "description": f"Look something up in {app}: a GET on an API path listed in a loaded skill, with real ids "
            "filled in and any query string. Runs at once, as the person (their own access). Several independent reads "
            "can be made together.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": f"Path after {prefix}, starting with /"}},
                "required": ["path"],
            },
        },
        {
            "name": "api_action",
            "description": f"Change something in {app}: a POST, PUT, PATCH or DELETE listed in a loaded skill. Nothing "
            "happens yet: the person sees your summary and the details on a Confirm card, and it runs (as them) only if "
            f"they tap Confirm. You then get {App}'s answer.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "method": {"type": "string", "enum": ["POST", "PUT", "PATCH", "DELETE"]},
                    "path": {"type": "string", "description": f"Path after {prefix} with real ids"},
                    "body": {"type": "object", "description": "JSON body exactly as the skill describes; omit when it has none"},
                    "summary": {
                        "type": "string",
                        "description": "One plain sentence saying exactly what will happen, with names (not ids) and the "
                        "key values. Include any price.",
                    },
                },
                "required": ["method", "path", "summary"],
            },
        },
        {
            "name": "remember",
            "description": "Keep a short note about this person for future chats: a lasting preference (how they like "
            "answers, their language, what they call things), their work (areas, price range, client types, goals, hours, "
            "vendors they like, deals they're focused on), or something they ask you to remember. Save it when they mention "
            "it; they don't have to ask. Not what the app already keeps, not one-off facts from a lookup, and never "
            "passwords, keys or card numbers. Your notes come with their questions.",
            "input_schema": {
                "type": "object",
                "properties": {"note": {"type": "string", "description": "One plain sentence, at most 300 characters"}},
                "required": ["note"],
            },
        },
        {
            "name": "forget",
            "description": "Delete one of your notes about this person (when they ask, or it's no longer true).",
            "input_schema": {
                "type": "object",
                "properties": {"note_id": {"type": "string", "description": "The note's id from the list at the top"}},
                "required": ["note_id"],
            },
        },
        {
            "name": "show_buttons",
            "description": "Show tappable buttons under your reply. Use it whenever the person has to pick from a short "
            "list (which listing, which form, a package, yes or no) instead of making them type, and to hand over a link. "
            "Each button has a label and exactly one of: reply (tapping sends this text as their next message), open (a "
            f"page of {app} like /reels, or an https:// link), copy (copies the text), text (opens their phone's text "
            "message app with this message), email (opens their email app with this body; add subject). Call it once, "
            "last, with your question or result written in your reply.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "buttons": {
                        "type": "array",
                        "maxItems": 12,
                        "items": {
                            "type": "object",
                            "properties": {k: {"type": "string"} for k in ("label", *BUTTON_KINDS, "subject")},
                            "required": ["label"],
                        },
                    }
                },
                "required": ["buttons"],
            },
        },
    ]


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


def last_question(messages: list[AnyMessage]) -> int:
    return max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)


def has_words(content: Any) -> bool:
    if isinstance(content, str):
        return bool(content.strip())
    return any(isinstance(b, dict) and b.get("type") == "text" and (b.get("text") or "").strip() for b in content)


def answered(messages: list[AnyMessage]) -> bool:
    """Whether this turn's replies (since the question) already say something in words, or were already asked to once
    (a model that still doesn't isn't asked again: no loop)."""
    turn = messages[last_question(messages) + 1:]
    return any((isinstance(m, AIMessage) and has_words(m.content)) or (isinstance(m, ToolMessage) and m.content == NO_WORDS) for m in turn)


NO_WORDS = ("Shown, but your reply has no words yet. Now write the answer itself in a sentence or two (the number, names or "
            "result, or plainly that you can't); it appears above the buttons. Don't call show_buttons again.")


def for_model(messages: list[AnyMessage], web: bool, old_web: bool = True) -> list[AnyMessage]:
    """The history to send. Search and fetch blocks go back as they came, so Claude can still cite them, except calls
    never finished (the turn was stopped). With web off (or `old_web` False: earlier questions' filtering container has
    expired, see answer()) what was found is left out there and only the words stay. Requests otherwise only grow at
    the end (thinking and the prompt cache stay valid)."""
    asked = last_question(messages)
    out: list[AnyMessage] = []
    for i, m in enumerate(messages):
        if not isinstance(m, AIMessage) or not isinstance(m.content, list):
            out.append(m)
            continue
        found = {b.get("tool_use_id") for b in m.content if server_block(b) and b.get("type") != "server_tool_use"}
        words_only = not web or (i < asked and not old_web)
        kept = [b for b in m.content if not server_block(b)
                or not (words_only or (b.get("type") == "server_tool_use" and i < asked and b.get("id") not in found))]
        if words_only:
            kept = [{k: v for k, v in b.items() if k != "citations"} if isinstance(b, dict) else b for b in kept]
        if kept or m.tool_calls:
            out.append(m if kept == m.content else m.model_copy(update={"content": kept}))
    return out


@dataclass
class Ctx:
    """Per-request context: never stored in the checkpoints (it carries the person's session headers)."""

    caller: Caller
    store: Store
    thread_id: str
    model_name: str | None = None
    searches: int = 0  # web searches allowed for this question; 0 = web search is off
    fetches: int = 0  # pages Kohda may read for this question; 0 = web fetch is off
    sites: tuple[str, list[str]] = field(default_factory=lambda: ("any", []))  # ("only" | "block", domains)
    message_id: str | None = None  # the question being answered (RAG logs and memory sources)


def _union(old: list[str], new: list[str]) -> list[str]:
    return old + [n for n in new if n not in old]


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    skills: Annotated[list[str], _union]
    halt: bool


def tokens_of(message: AIMessage) -> dict[str, int]:
    """LangChain's input_tokens includes cache reads and writes; split them back out (uncached input, as billed)."""
    u = message.usage_metadata or {}
    details = u.get("input_token_details") or {}
    read = int(details.get("cache_read") or 0)
    write = int(details.get("cache_creation") or 0) or int(details.get("ephemeral_5m_input_tokens") or 0) + int(
        details.get("ephemeral_1h_input_tokens") or 0
    )
    return {"input": max(int(u.get("input_tokens") or 0) - read - write, 0), "output": int(u.get("output_tokens") or 0),
            "cache_read": read, "cache_write": write}


NEW_UUID = "$new_uuid"


def fill_ids(value: Any, call_id: str) -> Any:
    """Each "$new_uuid" in a body becomes a fresh UUID. Derived from the tool call id, so re-running this step after
    Confirm (LangGraph replays the node) gives the same ids, and an order is never placed twice."""
    n = 0

    def walk(v: Any) -> Any:
        nonlocal n
        if v == NEW_UUID:
            n += 1
            return str(uuid.uuid5(uuid.NAMESPACE_URL, f"kohda:{call_id}:{n}"))
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    return walk(value)


def _result(call_id: str, text: str, error: bool = False, artifact: Any = None) -> ToolMessage:
    return ToolMessage(content=text, tool_call_id=call_id, status="error" if error else "success", artifact=artifact)


RAG_TOOLS = ("search_knowledge", "get_document", "search_memories")


def turn_searches(messages: list[AnyMessage]) -> tuple[list[str], int]:
    """This question's knowledge searches so far (their keys, to stop repeats and bound them) and how many sources were
    numbered already (auto reference material + earlier searches), so [S…] numbers never clash within a question."""
    asked = last_question(messages)
    q = messages[asked] if messages and isinstance(messages[asked], HumanMessage) else None
    numbered = len(q.additional_kwargs.get("ragSources", [])) if q is not None else 0
    keys: list[str] = []
    for m in messages[asked + 1:]:
        if isinstance(m, ToolMessage) and isinstance(m.artifact, dict) and "key" in m.artifact:
            keys.append(m.artifact["key"])
            numbered += int(m.artifact.get("count", 0))
    return keys, numbered


def build_graph(model: BaseChatModel, checkpointer: Any):
    r = rag_runtime.rag()  # started before the graph (main.lifespan); None = Kohda as before
    tools_given = tools_for(profile()) + (r.tools() if r else [])
    lean = bool(r) and rag_settings().prompt_mode == "lean"

    async def answer(ctx: Ctx, messages: list[AnyMessage]) -> Any:
        web = ([web_search(ctx.searches, ctx.sites)] if ctx.searches else []) + ([web_fetch(ctx.fetches, ctx.sites)] if ctx.fetches else [])
        # Their chosen languages go last: the shared instructions before them stay the same for everyone.
        system = SystemMessage(system_prompt(ctx.caller.is_staff, search=bool(ctx.searches), fetch=bool(ctx.fetches), rag=bool(r), lean=lean)
                               + language_rule(ctx.caller.languages))
        if r:  # a long chat: its start goes as a summary (RAG_SUMMARIES_ENABLED); the saved chat is unchanged
            messages = await compress(r, r.scope(ctx.caller), ctx.thread_id, messages)
        # The search and fetch tools filter what they find with code in an Anthropic container. Its id goes back with
        # the request while it lives (within a question it always does). Once it has expired, earlier questions'
        # search parts that the code made can't be sent back: their words stay, what was found is left out.
        container, expires = container_of(messages)
        alive = bool(container) and (expires is None or expires > datetime.now(UTC) + timedelta(minutes=5))
        older = messages[: last_question(messages)]
        old_web = alive or not any(ran_code(b) for m in older if isinstance(m, AIMessage) and isinstance(m.content, list) for b in m.content)
        extra = {"container": container} if web and alive else {}
        # cache_control: Anthropic caches the instructions, tools and history up to the newest message.
        return await model.bind_tools([*tools_given, *web]).ainvoke([system, *for_model(messages, bool(web), old_web)],
                                                                    cache_control={"type": "ephemeral"}, **extra)

    async def agent(state: State, runtime: Runtime[Ctx]) -> dict:
        ctx = runtime.context
        messages = state.get("messages", [])
        reply: Any = None
        for tries in range(3):
            try:
                reply = await answer(ctx, messages)
                break
            except anthropic.BadRequestError as error:
                # Switched off in the Claude Console (Settings > Capabilities), or a site list the organization's
                # own web settings don't allow: answer without that tool rather than not at all.
                said = str(error)
                fetch = bool(ctx.fetches) and re.search(r"web.?fetch", said, re.IGNORECASE)
                web = (ctx.searches or ctx.fetches) and re.search(r"web.?(search|fetch)|domain", said, re.IGNORECASE)
                if tries == 2 or not web:
                    raise
                log.warning("Answering without %s; check the Claude Console (Settings > Capabilities) and Kohda's site list. %s",
                            "web fetch" if fetch else "the web", error)
                ctx.fetches = 0
                if not fetch:
                    ctx.searches = 0
        if isinstance(reply, AIMessage):
            await ctx.store.add_usage(ctx.thread_id, ctx.caller, ctx.model_name, 0, {**tokens_of(reply), "searches": searches_in(reply)})
        return {"messages": [reply], "halt": False}

    async def tools(state: State, runtime: Runtime[Ctx]) -> dict:
        ctx = runtime.context
        staff = ctx.caller.is_staff
        shared = ctx.caller.channel == "slack_channel"  # others can read the answer: no private skills
        last = state["messages"][-1]
        assert isinstance(last, AIMessage)
        loaded = list(state.get("skills", []))
        usable = [n for n in loaded if not (shared and (s := skill(n, staff)) and s.private)]
        results: dict[str, ToolMessage] = {}
        reads: list[tuple[str, str, str, Any]] = []  # (call id, method, path, body): lookups and instant changes
        notes: list[tuple[str, str, str]] = []  # (call id, "remember" | "forget", text or note id)
        knowledge: list[tuple[str, str, dict]] = []  # (call id, tool, args): RAG searches, read-only
        proposals: list[Proposal] = []

        for bad in last.invalid_tool_calls:
            if bad.get("id"):
                results[bad["id"]] = _result(bad["id"], "That call was cut off or malformed. Try again.", True)

        for call in last.tool_calls:
            cid, name, args = call["id"], call["name"], call.get("args") or {}
            if name == "load_skill":
                found = skill(str(args.get("name", "")), staff)
                if not found:
                    results[cid] = _result(cid, "No such skill for this person. Use a name from 'Skills you can load'.", True)
                elif shared and found.private:
                    results[cid] = _result(cid, f"{found.title} can't be used in a shared Slack channel, where others read the answer. "
                                           f"Tell the person to ask in a direct message to {profile().name} or in the {profile().app} chat.", True)
                else:
                    loaded = loaded if found.name in loaded else [*loaded, found.name]
                    usable = usable if found.name in usable else [*usable, found.name]
                    results[cid] = _result(cid, f"# {found.title} (skill loaded)\n\n{found.body}")
            elif name == "api_read":
                path = str(args.get("path", ""))
                _, error = check("GET", path, usable, staff)
                if error:
                    results[cid] = _result(cid, error, True)
                else:
                    reads.append((cid, "GET", path, None))
            elif name == "api_action":
                method, path = str(args.get("method", "")).upper(), str(args.get("path", ""))
                summary = " ".join(str(args.get("summary", "")).split())
                body = args.get("body")
                found, error = check(method, path, usable, staff)
                if method == "GET":
                    error = "Use api_read to look things up; api_action is only for changes."
                elif not error and not (5 <= len(summary) <= 300):
                    error = "Write a summary of 5 to 300 characters saying what will happen."
                elif not error and body is not None and not isinstance(body, dict):
                    error = "body must be a JSON object."
                if error or not found:
                    results[cid] = _result(cid, error or "Not allowed.", True)
                elif profile().is_instant(method, path):
                    reads.append((cid, method, path, fill_ids(body, cid)))
                else:
                    proposals.append(Proposal(cid, found.name, method, path, fill_ids(body, cid), summary))
            elif name in ("remember", "forget"):
                value = " ".join(str(args.get("note" if name == "remember" else "note_id", "")).split())
                if not value or len(value) > 300:
                    results[cid] = _result(cid, "Give a note of 1 to 300 characters." if name == "remember" else "Give the note's id.", True)
                else:
                    notes.append((cid, name, value))
            elif name in RAG_TOOLS and r:
                knowledge.append((cid, name, args))
            elif name == "show_buttons":
                shown = clean_buttons(args)
                # Buttons are never the whole reply: with no words yet this turn, the model writes them first.
                results[cid] = (_result(cid, shown, True) if isinstance(shown, str)
                                else _result(cid, NO_WORDS) if not answered(state["messages"])
                                else _result(cid, "Shown under your reply. Wait for the person now."))
            else:
                results[cid] = _result(cid, f"Unknown tool {name}.", True)

        halt = False
        extra: list[AnyMessage] = []
        if proposals:
            # Runs again from the top when resumed: everything above is free of side effects, and this insert is idempotent.
            await ctx.store.add_proposals(ctx.thread_id, ctx.caller, proposals)
            decision = interrupt({"actions": [p.tool_call_id for p in proposals]})
            kind = decision.get("decision") if isinstance(decision, dict) else None
            if kind == "confirm":
                claimed = {a["tool_call_id"]: a for a in await ctx.store.thread_actions(ctx.thread_id) if a["status"] == "running"}
                for p in proposals:  # one after another, in the order proposed
                    row = claimed.get(p.tool_call_id)
                    if not row:
                        results[p.tool_call_id] = _result(p.tool_call_id, "Not run: it was no longer waiting for Confirm.", True)
                        continue
                    ok, text = await api.call(ctx.caller, p.method, p.path, p.body)
                    await ctx.store.finish(row["id"], "done" if ok else "failed", text[:2000])
                    results[p.tool_call_id] = _result(p.tool_call_id, (f"Done. {profile().App} answered: " if ok else "Failed: ") + text, not ok)
            else:
                note = CANCELLED if kind == "cancel" else EXPIRED
                for p in proposals:
                    results[p.tool_call_id] = _result(p.tool_call_id, note)
                for cid, *_ in [*reads, *notes, *knowledge]:
                    results[cid] = _result(cid, SKIPPED)
                reads, notes, knowledge = [], [], []
                halt = True
                if kind == "cancel":
                    extra.append(AIMessage(content=OKAY))

        if reads:
            # Runs only after any Confirm above, so a node replayed on resume never repeats an instant change.
            answers = await asyncio.gather(*(api.call(ctx.caller, m, path, body) for _, m, path, body in reads))
            for (cid, m, _, _), (ok, text) in zip(reads, answers, strict=True):
                results[cid] = _result(cid, text if m == "GET" or not ok else f"Done. {profile().App} answered: {text}", not ok)

        if knowledge and r:
            keys, numbered = turn_searches(state["messages"])
            emb = rer = searched = 0
            for cid, name, args in knowledge:  # one after another: each sees the searches before it (bounds, numbering)
                try:
                    text, artifact, bad = await r.run_tool(ctx.caller, name, args, thread_id=ctx.thread_id, offset=numbered,
                                                           app=profile().app, already=keys)
                except Exception:
                    log.exception("RAG tool %s failed", name)
                    text, artifact, bad = "Knowledge search isn't available right now. Answer without it or say so.", None, True
                if artifact and "key" in artifact:
                    keys.append(artifact["key"])
                    numbered += int(artifact.get("count", 0))
                    searched += 1
                    emb += int(artifact.get("embedding_tokens", 0))
                    rer += int(artifact.get("rerank_tokens", 0))
                results[cid] = _result(cid, text, bad, artifact)
            if searched and rag_settings().track_usage:
                await ctx.store.add_usage(ctx.thread_id, ctx.caller, None, 0, {"embedding_tokens": emb, "rerank_tokens": rer, "retrievals": searched})

        memory = r if r and rag_settings().memory_enabled else None
        for cid, kind, value in notes:
            if memory and ctx.caller.channel == "slack_channel":
                results[cid] = _result(cid, "Notes aren't read or saved in a shared channel. Ask in a direct message.", True)
                continue
            if memory:
                if kind == "remember":
                    mid, what = await memory.remember(ctx.caller, value, ctx.message_id)
                    results[cid] = _result(cid, f"Saved as note {mid} ({what})." if mid else what, not mid)
                else:
                    gone = await memory.forget(ctx.caller, value)
                    results[cid] = _result(cid, "Forgotten." if gone else "No such note.", not gone)
                continue
            if kind == "remember":
                saved = await ctx.store.add_note(ctx.caller.id, value)
                results[cid] = (_result(cid, f"Saved as note {saved}.") if saved
                                else _result(cid, "Too many notes: forget an old one first.", True))
            else:
                gone = await ctx.store.forget_note(ctx.caller.id, value)
                results[cid] = _result(cid, "Forgotten." if gone else "No such note.", not gone)

        # Buttons alone end the turn: the reply that drew them already said everything (no extra, empty model turn).
        # With no words yet this turn, the model goes on once more to write them (the buttons are kept).
        if not halt and last.tool_calls and all(c["name"] == "show_buttons" for c in last.tool_calls) \
                and not last.invalid_tool_calls and all(results[c["id"]].status != "error" for c in last.tool_calls) \
                and answered(state["messages"]):
            halt = True

        ordered = [results[c["id"]] for c in last.tool_calls if c["id"] in results]
        ordered += [m for cid, m in results.items() if cid not in {c["id"] for c in last.tool_calls}]
        return {"messages": [*ordered, *extra], "skills": loaded, "halt": halt}

    def after_agent(state: State) -> Literal["tools", "agent", "__end__"]:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage):
            return END
        if last.tool_calls or last.invalid_tool_calls:
            return "tools"
        # Anthropic pauses a long search turn; sending it back as it is lets Claude go on.
        return "agent" if last.response_metadata.get("stop_reason") == "pause_turn" else END

    def after_tools(state: State) -> Literal["agent", "__end__"]:
        return END if state.get("halt") else "agent"

    graph = StateGraph(State, context_schema=Ctx)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", after_agent)
    graph.add_conditional_edges("tools", after_tools)
    return graph.compile(checkpointer=checkpointer)
