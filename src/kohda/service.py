"""What the HTTP routes do: ask, confirm, cancel, show a conversation, and the admin log and usage."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import anthropic
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from . import files, images
from .about import MARK, about_person, forget_about
from .agent import Ctx, clean_buttons, fetches_in, searches_in
from .api import Caller
from .config import settings
from .rag import runtime as rag_runtime
from .rag.config import VOYAGE_PRICES, rag_settings
from .rag.retrieval import needs_knowledge
from .rules import Rules, current
from .skills import agent, load_all, visible
from .store import Store

# USD per million tokens: input, output, cache read, cache write (5-minute). For the admin estimate only.
RATES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4, 20, 0.2, 5),
    "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
    "claude-haiku-5-5": (0.1, 0.5, 0.01, 0.125),
}


# USD per web search (the words it finds are billed as input tokens on top).
SEARCH_COST = 0.01


class KohdaError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def model_failure(error: Exception) -> KohdaError:
    name = agent().name
    reason = str(error)[:500]
    status = getattr(error, "status_code", None)
    logging.getLogger("kohda").warning("Anthropic refused (%s): %s", status, reason)
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return KohdaError(503, "assistant_key", f"{name}'s Anthropic key was rejected. Check KOHDA_ANTHROPIC_API_KEY.")
    if isinstance(error, anthropic.RateLimitError):
        return KohdaError(429, "rate_limited", f"{name} is busy right now. Try again in a minute.")
    if isinstance(error, anthropic.BadRequestError) and re.search(r"credit|billing|balance", reason, re.I):
        return KohdaError(503, "assistant_credit", f"{name}'s Anthropic account is out of credit.")
    return KohdaError(502, "assistant_failed", f"{name} couldn't answer just now. Try again.",
                      {"anthropicStatus": status, "reason": reason})


Emit = Callable[[dict], None]
"""Where a streamed answer goes, one event at a time (see Service._stream)."""


def _delta(content: Any) -> tuple[str, int | None]:
    """The visible words in one streamed piece, spaces kept (thinking and tool input left out), and which block of the
    message they belong to."""
    if isinstance(content, str):
        return content, None
    blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return "".join(b.get("text") or "" for b in blocks), blocks[-1].get("index") if blocks else None


class Service:
    def __init__(self, graph: Any, store: Store):
        self.graph = graph
        self.store = store

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _cfg(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": settings().max_steps * 2 + 2}

    async def _ctx(self, caller: Caller, thread_id: str, message_id: str | None = None) -> Ctx:
        rules, _ = await current(self.store)
        searches = rules.searchesPerQuestion if rules.webSearch else 0
        if searches and rules.searchesPerDay:
            searches = max(0, min(searches, rules.searchesPerDay - await self.store.searches_today(caller.id)))
        fetches = rules.fetchesPerQuestion if rules.webFetch else 0
        return Ctx(caller=caller, store=self.store, thread_id=thread_id, model_name=settings().model, searches=searches,
                   fetches=fetches, sites=(rules.sitesMode, list(rules.sites)), message_id=message_id)

    async def _own(self, caller: Caller, thread_id: str) -> dict:
        row = await self.store.get_thread(caller.id, thread_id)
        if not row:
            raise KohdaError(404, "not_found", "Conversation not found.")
        return row

    async def _stream(self, ctx: Ctx, payload: Any, emit: Emit) -> None:
        """Run the graph, passing on the words as the model writes them:
          {"type": "text", "text": …}     more of the answer (a later message of the same turn starts with a blank line)
          {"type": "steps", "steps": […]} what has been looked up or done so far
        The final thread, with buttons and the Confirm card, is what ask/confirm return."""
        writing: str | None = None  # the message being written, and its block (words cited from the web come in several)
        block: int | None = None
        spoke = False
        turn: list[Any] = []
        steps: list[str] = []
        async for mode, data in self.graph.astream(payload, self._cfg(ctx.thread_id), context=ctx,
                                                   stream_mode=["messages", "updates"]):
            if mode == "messages":
                message = data[0]
                if not isinstance(message, AIMessage):
                    continue
                used = {b.get("name") for b in message.content if isinstance(b, dict) and b.get("type") == "server_tool_use"}
                # The filtering code (code_execution…) only runs for the web tools: it counts as searching.
                news = [live for wanted, live, done in ((used - {"web_fetch"}, SEARCHING, SEARCHED), ("web_fetch" in used, READING, READ))
                        if wanted and live not in steps and done not in steps]
                if news:
                    steps = [*steps, *news]
                    emit({"type": "steps", "steps": steps})
                text, index = _delta(message.content)
                follows = message.id == writing and (index is None or block is None or index <= block + 1)
                if not follows:
                    if not text.strip():
                        continue  # nothing visible from this part yet
                    writing = message.id
                    text = ("\n\n" if spoke else "") + text.lstrip()
                if index is not None:
                    block = index
                if text:
                    spoke = True
                    emit({"type": "text", "text": text})
            else:
                for update in data.values():
                    if isinstance(update, dict):
                        turn += update.get("messages", [])
                shown = present(turn, [], ctx.caller.is_staff, live=True)
                next_steps = shown[-1].get("steps", []) if shown else []
                if next_steps != steps:
                    steps = next_steps
                    emit({"type": "steps", "steps": steps})

    async def _run(self, caller: Caller, thread_id: str, payload: Any, emit: Emit | None = None, message_id: str | None = None) -> None:
        try:
            ctx = await self._ctx(caller, thread_id, message_id)
            if emit:
                await self._stream(ctx, payload, emit)
            else:
                await self.graph.ainvoke(payload, self._cfg(thread_id), context=ctx)
        except GraphRecursionError:
            await self._close_open_calls(thread_id, "Not run: stopped after too many steps.",
                                         "I stopped because this was taking too many steps. Ask again with something narrower.")
        except anthropic.APIError as error:
            raise model_failure(error) from error
        finally:
            await self.store.touch(thread_id)

    async def _close_open_calls(self, thread_id: str, note: str, reply: str | None = None) -> None:
        """Answer tool calls left without results (a step limit, an error mid-way) so the history stays valid."""
        state = await self.graph.aget_state(self._cfg(thread_id))
        if state.interrupts:
            return
        messages = state.values.get("messages", [])
        answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
        last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        open_ids = [c["id"] for c in (last_ai.tool_calls if last_ai else []) if c["id"] not in answered]
        update: list[Any] = [ToolMessage(content=note, tool_call_id=i, status="error") for i in open_ids]
        if reply:
            update.append(AIMessage(content=reply))
        if update:
            await self.graph.aupdate_state(self._cfg(thread_id), {"messages": update, "halt": True}, as_node="tools")

    # ---------------------------------------------------------------- reading

    async def status(self, caller: Caller) -> dict:
        rules, _ = await current(self.store)
        return {"enabled": bool(settings().anthropic_api_key), "name": agent().name,
                "dailyLimit": rules.limit("messagesPerDay") or 0,  # 0 = no limit
                "usedToday": await self.store.questions_today(caller.id)}

    async def list_threads(self, caller: Caller) -> list[dict]:
        rows = await self.store.list_threads(caller.id)
        return [{"id": r["id"], "title": r["title"], "updatedAt": r["updated_at"].isoformat()} for r in rows]

    async def thread(self, caller: Caller, thread_id: str) -> dict:
        row = await self._own(caller, thread_id)
        state = await self.graph.aget_state(self._cfg(thread_id))
        actions = await self.store.thread_actions(thread_id)
        return {
            "id": row["id"],
            "title": row["title"],
            "messages": present(state.values.get("messages", []), actions, caller.is_staff),
            "pending": [
                {"id": a["id"], "label": skill_title(a["skill"]), "summary": a["summary"], "fields": fields_of(a["body"])}
                for a in actions if a["status"] == "pending"
            ],
        }

    # ---------------------------------------------------------------- asking and deciding

    async def ask(self, caller: Caller, text: str, thread_id: str | None, attachments: list[dict] | None = None,
                  emit: Emit | None = None) -> dict:
        s = settings()
        text = text.strip()
        if not text:
            raise KohdaError(400, "bad_request", "Type a question first.")
        if len(text) > 4000:
            raise KohdaError(400, "bad_request", "That's too long. Keep it under 4000 characters.")
        if not s.anthropic_api_key:
            raise KohdaError(503, "assistant_off", f"{agent().name} isn't set up yet (no Anthropic key).")
        rules, _ = await current(self.store)
        daily = rules.limit("messagesPerDay")
        if daily and await self.store.questions_today(caller.id) >= daily:
            raise KohdaError(429, "daily_limit", f"You've reached today's limit of {daily} question{'s' if daily > 1 else ''}. Try again tomorrow.")

        if thread_id:
            await self._own(caller, thread_id)
            state = await self.graph.aget_state(self._cfg(thread_id))
            asked = sum(1 for m in state.values.get("messages", []) if isinstance(m, HumanMessage))
            full = rules.limit("messagesPerChat")
            if full and asked >= full:
                raise KohdaError(409, "thread_full", "This conversation is full. Start a new chat.")
            if state.interrupts:
                # A change was waiting for Confirm and they asked something else: it doesn't happen.
                await self.store.move(thread_id, "pending", "expired", "Not confirmed: asked something else instead.")
                await self._run(caller, thread_id, Command(resume={"decision": "expire"}))
            else:
                await self._close_open_calls(thread_id, "Not run: the conversation moved on.")
        else:
            chats = rules.limit("chatsPerDay")
            if chats and await self.store.chats_today(caller.id) >= chats:
                raise KohdaError(429, "chat_limit", f"You've started today's limit of {chats} new chat{'s' if chats > 1 else ''}. Go on in one you already have, or try again tomorrow.")
            thread_id = await self.store.create_thread(caller, short_title(text))

        await self.store.add_usage(thread_id, caller, None, 1, {})
        zone = agent().timezone
        when = datetime.now(ZoneInfo(zone)).strftime("%a %b %-d %Y, %-I:%M %p")
        place = zone.rsplit("/", 1)[-1].replace("_", " ")
        # Said again only when it changed since it was last said in this chat (it stays in the history).
        said = _said_before((await self.graph.aget_state(self._cfg(thread_id))).values.get("messages", []))
        r = rag_runtime.rag()
        qid = f"q{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        rag_memory = await r.memory_block(caller, text, NOTES_MARK) if r and rag_settings().memory_enabled else None
        if r and rag_settings().memory_enabled:
            # Notes come from ai.memories (only those related to the question); in a shared channel, none.
            memory = with_recent(rag_memory, await self.store.list_threads(caller.id), thread_id) if caller.channel != "slack_channel" else ""
        else:
            memory = memory_note(await self.store.notes(caller.id), await self.store.list_threads(caller.id), thread_id)
        if not memory and said.get(NOTES_MARK, NO_NOTES) != NO_NOTES:
            memory = NO_NOTES
        known = [block for mark, block in ((MARK, await about_person(caller)), (NOTES_MARK, memory)) if block and block != said.get(mark)]
        if emit:
            emit({"type": "start"})
            if any(images.is_image(a) for a in attachments or []):
                emit({"type": "steps", "steps": [LOOKING]})
            if any(files.kind(a) for a in attachments or []):
                emit({"type": "steps", "steps": [READING_FILE]})
        pictures, shown = await images.look(caller, attachments or [])
        documents = await files.read(caller, attachments or [])
        found = None
        if r:
            if emit and rag_settings().auto_retrieve and needs_knowledge(text):
                emit({"type": "steps", "steps": [SEARCHING_KNOWLEDGE]})
            found = await r.auto_context(caller, text, thread_id, qid, agent().app)
            if found and rag_settings().track_usage:
                await self.store.add_usage(thread_id, caller, None, 0, {"embedding_tokens": found.embedding_tokens,
                                                                        "rerank_tokens": found.rerank_tokens, "retrievals": 1})
        question = HumanMessage(
            id=qid,
            content=[
                {"type": "text", "text": f"[{when} {place} time. Asked by {caller.name} ({caller.role}, {caller.email}).]"},
                *({"type": "text", "text": block} for block in known),
                *([{"type": "text", "text": attachment_note(attachments)}] if attachments else []),
                *([{"type": "text", "text": found.context}] if found else []),
                *pictures,
                *documents,
                {"type": "text", "text": text},
            ],
            # Shown on the person's chat bubble (images by their upload id); the model reads the note above.
            # fileIds: the images handed to Claude, deleted from Anthropic with the chat.
            additional_kwargs={"attachments": [{"name": a["name"], "mimeType": a["mimeType"], **({"id": a["id"]} if images.is_image(a) else {})}
                                               for a in attachments or []],
                               **({"fileIds": list(shown.values())} if shown else {}),
                               **({"ragSources": found.sources()} if found else {})},
        )
        await self._run(caller, thread_id, {"messages": [question]}, emit, message_id=qid)
        return await self.thread(caller, thread_id)

    async def confirm(self, caller: Caller, thread_id: str, emit: Emit | None = None) -> dict:
        await self._own(caller, thread_id)
        claimed = await self.store.move(thread_id, "pending", "running")
        if not claimed:
            raise KohdaError(409, "nothing_pending", "Nothing is waiting for your confirmation.")
        if emit:
            emit({"type": "start"})
        await self._run(caller, thread_id, Command(resume={"decision": "confirm"}), emit)
        forget_about(caller)
        return await self.thread(caller, thread_id)

    async def cancel(self, caller: Caller, thread_id: str) -> dict:
        await self._own(caller, thread_id)
        if await self.store.move(thread_id, "pending", "cancelled", "Cancelled by the person."):
            await self._run(caller, thread_id, Command(resume={"decision": "cancel"}))
        return await self.thread(caller, thread_id)

    async def delete(self, caller: Caller, thread_id: str, checkpointer: Any) -> dict:
        await self._own(caller, thread_id)
        await self.store.move(thread_id, "pending", "cancelled", "Chat deleted before it was confirmed.")
        messages = (await self.graph.aget_state(self._cfg(thread_id))).values.get("messages", [])
        await images.forget([f for m in messages if isinstance(m, HumanMessage) for f in m.additional_kwargs.get("fileIds", [])])
        await checkpointer.adelete_thread(thread_id)
        if (r := rag_runtime.rag()) is not None:
            await r.summaries.delete(thread_id)
        await self.store.delete_thread(thread_id)
        return {"deleted": True}

    # ---------------------------------------------------------------- admin

    async def rules(self) -> dict:
        rules, saved = await current(self.store)
        return {**rules.model_dump(), "updatedBy": saved["updated_by"] if saved else None,
                "updatedAt": saved["updated_at"].isoformat() if saved else None}

    async def save_rules(self, caller: Caller, rules: Rules) -> dict:
        await self.store.save_rules(rules.model_dump(), caller.name)
        return await self.rules()

    async def key_status(self, days: int) -> dict:
        """Kohda's own keys (set + last 4 characters, never the key) and what it spent with each over `days` (the admin
        panel's API keys page). Voyage = embeddings + reranking; Anthropic = the rest (None when the model's price is unknown)."""
        s, r = settings(), rag_settings()
        people = (await self.usage(days))["people"]
        voyage = sum(p["ragCost"] for p in people)
        known = all(p["cost"] is not None for p in people)

        def tail(key: str) -> dict:
            key = (key or "").strip()
            return {"set": bool(key), "last4": key[-4:] if key else None}

        return {
            "anthropic": {**tail(s.anthropic_api_key), "model": s.model,
                          "costUsd": round(sum(p["cost"] - p["ragCost"] for p in people), 4) if known else None},
            "voyage": {**tail(r.voyage_api_key), "model": r.embedding_model, "enabled": r.enabled,
                       "tokens": sum(p["embeddingTokens"] + p["rerankTokens"] for p in people), "costUsd": round(voyage, 4)},
        }

    async def action_log(self) -> list[dict]:
        return [
            {"id": a["id"], "threadId": a["thread_id"], "userName": a["user_name"], "userEmail": a["user_email"],
             "tool": f"{a['method']} {a['path']}", "label": skill_title(a["skill"]), "summary": a["summary"],
             "fields": fields_of(a["body"]), "status": a["status"], "result": a["result"],
             "createdAt": a["created_at"].isoformat(), "decidedAt": a["decided_at"].isoformat() if a["decided_at"] else None}
            for a in await self.store.action_log()
        ]

    async def usage(self, days: int) -> dict:
        s = settings()
        rate = RATES.get(s.model)
        people = []
        for r in await self.store.usage(days):
            p = {"name": r["name"], "email": r["email"], "questions": int(r["questions"] or 0), "input": int(r["input"] or 0),
                 "output": int(r["output"] or 0), "cacheRead": int(r["cache_read"] or 0), "cacheWrite": int(r["cache_write"] or 0),
                 "searches": int(r["searches"] or 0)}
            p["embeddingTokens"], p["rerankTokens"], p["retrievals"] = (int(r.get(k) or 0) for k in ("embedding_tokens", "rerank_tokens", "retrievals"))
            rag_cost = (p["embeddingTokens"] * VOYAGE_PRICES.get(rag_settings().embedding_model, 0)
                        + p["rerankTokens"] * VOYAGE_PRICES.get(rag_settings().rerank_model_name, 0)) / 1e6
            p["cost"] = ((p["input"] * rate[0] + p["output"] * rate[1] + p["cacheRead"] * rate[2] + p["cacheWrite"] * rate[3]) / 1e6
                         + p["searches"] * SEARCH_COST + rag_cost) if rate else None
            p["ragCost"] = rag_cost
            people.append(p)
        people.sort(key=lambda p: (-(p["cost"] or 0), -p["questions"]))
        return {
            "days": days, "model": s.model, "enabled": bool(s.anthropic_api_key), "people": people,
            "totals": {"questions": sum(p["questions"] for p in people), "actionsRun": await self.store.actions_run(days),
                       "searches": sum(p["searches"] for p in people),
                       "retrievals": sum(p["retrievals"] for p in people), "embeddingTokens": sum(p["embeddingTokens"] for p in people),
                       "cost": sum(p["cost"] or 0 for p in people) if rate else None},
        }


# ---------------------------------------------------------------- turning the history into chat bubbles


def short_title(text: str) -> str:
    one = " ".join(text.split())
    return one if len(one) <= 80 else one[:77].rstrip() + "…"


def skill_title(name: str) -> str:
    found = load_all()[1].get(name)
    return found.title if found else name


def _humanize(key: str) -> str:
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key).replace("_", " ").strip()
    return words[:1].upper() + words[1:].lower()


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def fields_of(body: Any) -> list[list[str]]:
    """The Confirm card's details: each field of the body in plain words. Nested objects become "Options › Style"
    lines; generated ids are left out (they mean nothing to the person)."""
    out: list[list[str]] = []

    def add(label: str, value: Any) -> None:
        if value is None or value == "" or value == [] or value == {}:
            return
        if isinstance(value, str) and UUID.match(value):
            return
        if isinstance(value, dict):
            for k, v in value.items():
                add(f"{label} › {_humanize(k)}" if label else _humanize(k), v)
            return
        if isinstance(value, bool):
            shown = "Yes" if value else "No"
        elif isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
            shown = ", ".join(str(v) for v in value)
        elif isinstance(value, list):
            shown = "\n".join(f"{i}. " + "; ".join(f"{_humanize(k)}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                                                   for k, v in item.items() if v not in (None, "", [], {}))
                              if isinstance(item, dict) else f"{i}. {item}" for i, item in enumerate(value, 1))
        else:
            shown = str(value)
        out.append([label, shown if len(shown) <= 2000 else shown[:2000] + "…"])

    if isinstance(body, dict):
        add("", body)
    return out[:30]


NOTES_MARK = "[Your memory: "
NO_NOTES = f"{NOTES_MARK}you have no notes about this person now.]"


def _said_before(messages: list[Any]) -> dict[str, str]:
    """The newest 'about' and memory blocks already in this chat, by how they start."""
    said: dict[str, str] = {}
    for m in messages:
        if isinstance(m, HumanMessage) and isinstance(m.content, list):
            for block in m.content[1:-1]:  # between the header line and the person's own words
                text = block.get("text", "") if isinstance(block, dict) else ""
                for mark in (MARK, NOTES_MARK):
                    if text.startswith(mark):
                        said[mark] = text
    return said


def memory_note(notes: list[dict], threads: list[dict], thread_id: str) -> str:
    """What carries over between chats: the notes kept with remember, and the titles of their recent other chats."""
    parts = []
    if notes:
        parts.append("your notes about this person (from earlier chats; id: note):\n" + "\n".join(f"- {n['id']}: {n['note']}" for n in notes))
    recent = [t["title"] for t in threads if t["id"] != thread_id][:8]
    if recent:
        parts.append("Their recent other chats with you: " + "; ".join(recent))
    return f"{NOTES_MARK}{chr(10).join(parts)}]" if parts else ""


def with_recent(block: str | None, threads: list[dict], thread_id: str) -> str:
    """The RAG memory block (relevant notes only) with the titles of their recent chats, like memory_note."""
    recent = [t["title"] for t in threads if t["id"] != thread_id][:8]
    tail = ("Their recent other chats with you: " + "; ".join(recent)) if recent else ""
    if block:
        return block[:-1] + (f"\n{tail}]" if tail else "]")
    return f"{NOTES_MARK}{tail}]" if tail else ""


def attachment_note(attachments: list[dict]) -> str:
    """What the model is told about files the person attached (already uploaded by the app; ids from its upload API)."""
    lines = []
    for a in attachments:
        kind = a["mimeType"].split("/", 1)[0]
        size = f"{a['size'] / 1_000_000:.1f} MB" if a.get("size") else "size unknown"
        lines.append(f"- {a['name']} ({kind}, {size}): id {a['id']}")
    return "[Files the person attached to this message, already uploaded:\n" + "\n".join(lines) + "]"


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    # Words cited from the web are split into neighbouring blocks mid-sentence: those join as they are. Text on either
    # side of a search (or thinking) is a new paragraph.
    parts = [""]
    for b in content:
        if isinstance(b, dict) and b.get("type") == "text":
            parts[-1] += b.get("text") or ""
        else:
            parts.append("")
    return "\n\n".join(p.strip() for p in parts if p.strip())


SEARCHED = "Searched the web"
SEARCHING = "Searching the web…"
LOOKING = "Looking at your image…"
READING_FILE = "Reading your file…"
SEARCHING_KNOWLEDGE = "Searching Hub knowledge…"
SEARCHED_KNOWLEDGE = "Searched Hub knowledge"
CITED = re.compile(r"\[S(\d{1,2})\]")
READ = "Read a web page"
READING = "Reading a web page…"
MAX_SOURCES = 8


def _sources(content: Any) -> list[dict]:
    """The web pages the words cite."""
    return [{"title": " ".join(str(c.get("title") or c["url"]).split())[:120], "url": c["url"]}
            for b in (content if isinstance(content, list) else []) if isinstance(b, dict) and b.get("type") == "text"
            for c in b.get("citations") or [] if isinstance(c, dict) and re.match(r"https?://", str(c.get("url") or ""))]


MAX_FOUND = 5


def _found(content: Any) -> list[list[dict]]:
    """Pages read (web fetch) and each search's results, in rank order. Used when the answer has no citations: with
    filtered search, the code reads the results and Claude only sees what it kept, so it can't cite them."""
    lists: list[list[dict]] = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict) or not isinstance(b.get("content"), (list, dict)):
            continue
        if b.get("type") == "web_fetch_tool_result" and b["content"].get("type") == "web_fetch_result":
            lists.insert(0, [{"title": b["content"].get("title") or b["content"].get("url"), "url": b["content"].get("url")}])
        elif b.get("type") == "web_search_tool_result" and isinstance(b["content"], list):
            lists.append([{"title": r.get("title") or r.get("url"), "url": r.get("url")} for r in b["content"] if isinstance(r, dict)])
    return [[{"title": " ".join(str(x["title"]).split())[:120], "url": x["url"]} for x in found
             if re.match(r"https?://", str(x.get("url") or ""))] for found in lists]


def _top_found(lists: list[list[dict]]) -> list[dict]:
    """Pages read first, then each search's best results in turn; one per site."""
    out: list[dict] = []
    sites: set[str] = set()
    for rank in range(max((len(x) for x in lists), default=0)):
        for found in lists:
            if rank < len(found) and len(out) < MAX_FOUND:
                site = found[rank]["url"].split("/")[2].removeprefix("www.")
                if site not in sites:
                    sites.add(site)
                    out.append(found[rank])
    return out


IMAGES_PATH = "/assistant/images"


def _made_image(call: dict, result: Any) -> dict | None:
    """An image the app made in this tool call (POST /assistant/images, done), as the chat shows it."""
    args = call.get("args") or {}
    if call.get("name") != "api_action" or str(args.get("method", "")).upper() != "POST" or args.get("path") != IMAGES_PATH:
        return None
    text = result if isinstance(result, str) else ""
    start = text.find("{")
    try:
        return images.made(json.loads(text[start:])) if start >= 0 else None
    except ValueError:
        return None


def _coding_watch(call: dict, result: Any) -> dict | None:
    """A plan or build this call started on the Coding desk: the chat follows it live (its progress, then the plan or the
    preview), so the person doesn't have to ask again."""
    args = call.get("args") or {}
    if call.get("name") != "api_action" or str(args.get("method", "")).upper() != "POST":
        return None
    path = re.split(r"[?#]", str(args.get("path", "")))[0]
    if path not in ("/coding/plans", "/coding/tasks"):
        return None
    text = result if isinstance(result, str) else ""
    start = text.find("{")
    try:
        made = json.loads(text[start:]) if start >= 0 else None
    except ValueError:
        return None
    if not isinstance(made, dict):
        return None
    if path == "/coding/plans" and made.get("sessionId") and made.get("file"):
        title = str((args.get("body") or {}).get("title", ""))[:120]
        return {"kind": "plan", "session": str(made["sessionId"]), "file": str(made["file"]), "title": title}
    if path == "/coding/tasks" and made.get("id"):
        return {"kind": "task", "id": str(made["id"]), "number": made.get("number"), "title": str(made.get("title", ""))[:120]}
    return None


def _iso_from_id(message_id: str | None) -> str | None:
    m = re.match(r"^q(\d{13})-", message_id or "")
    return datetime.fromtimestamp(int(m.group(1)) / 1000).astimezone().isoformat() if m else None


def present(messages: list[Any], actions: list[dict], is_staff: bool, *, live: bool = False) -> list[dict]:
    by_call = {a["tool_call_id"]: a for a in actions}
    outcomes = {m.tool_call_id: m.status for m in messages if isinstance(m, ToolMessage)}
    answered = {m.tool_call_id: m.content for m in messages if isinstance(m, ToolMessage) and m.status != "error"}
    artifacts = {m.tool_call_id: m.artifact for m in messages if isinstance(m, ToolMessage) and isinstance(m.artifact, dict)}
    items: list[dict] = []
    at: str | None = None
    numbered: dict[int, dict] = {}  # this question's knowledge sources by [S…] number
    for m in messages:
        if isinstance(m, HumanMessage):
            numbered = {int(src["n"]): src for src in m.additional_kwargs.get("ragSources", [])}
            at = _iso_from_id(m.id) or at
            blocks = m.content if isinstance(m.content, list) else [{"type": "text", "text": m.content}]
            texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            item = {"role": "user", "text": texts[-1] if texts else "", "at": at}
            if m.additional_kwargs.get("attachments"):
                item["files"] = [{k: f[k] for k in ("name", "mimeType", "id") if k in f} for f in m.additional_kwargs["attachments"]]
            items.append(item)
            continue
        if not isinstance(m, AIMessage):
            continue
        reply = items[-1] if items and items[-1]["role"] == "assistant" else None
        if reply is None:
            reply = {"role": "assistant", "text": "", "steps": [SEARCHED_KNOWLEDGE] if numbered else [], "at": at}
            items.append(reply)
        said = _text(m.content).strip()
        if said:
            reply["text"] = f"{reply['text']}\n\n{said}" if reply["text"] else said
        if searches_in(m) and SEARCHED not in reply["steps"]:
            reply["steps"].append(SEARCHED)
        if fetches_in(m) and READ not in reply["steps"]:
            reply["steps"].append(READ)
        for call in m.tool_calls:
            for src in (artifacts.get(call["id"]) or {}).get("sources", []):
                numbered[int(src["n"])] = src
        for n in CITED.findall(said):
            src = numbered.get(int(n))
            refs = reply.setdefault("references", [])
            if src and int(n) not in {x["n"] for x in refs}:
                # Only documents that were really found, and only Hub pages that exist for them (never invented).
                refs.append({"n": int(n), "title": src["title"], **({"url": src["url"]} if src.get("url") else {})})
        for source in _sources(m.content):
            cited = reply.setdefault("sources", [])
            if len(cited) < MAX_SOURCES and source["url"] not in {c["url"] for c in cited}:
                cited.append(source)
        reply.setdefault("_found", []).extend(_found(m.content))
        for call in m.tool_calls:
            watch = _coding_watch(call, answered.get(call["id"]))
            if watch:
                reply.setdefault("coding", []).append(watch)
            picture = _made_image(call, answered.get(call["id"]))
            if picture and picture["id"] not in {p["id"] for p in reply.setdefault("images", [])}:
                reply["images"].append(picture)
            label = None
            if call["name"] == "api_read":
                found = next((s for s in visible(is_staff) if s.allows("GET", re.split(r"[?#]", str(call["args"].get("path", "")))[0])), None)
                label = f"Checked {found.title}" if found else "Looked something up"
                if live:
                    outcome = outcomes.get(call["id"])
                    if outcome is None:
                        label = f"Checking {found.title}…" if found else "Looking up information…"
                    elif outcome == "error":
                        label = f"Couldn't check {found.title}" if found else "Lookup failed"
            elif call["name"] == "search_knowledge":
                outcome = outcomes.get(call["id"])
                label = SEARCHING_KNOWLEDGE if live and outcome is None else SEARCHED_KNOWLEDGE
            elif call["name"] == "get_document":
                label = "Read a Hub document"
            elif call["name"] == "search_memories":
                label = "Checked my notes"
            elif call["name"] in ("remember", "forget"):
                label = "Saved to memory" if call["name"] == "remember" else "Removed from memory"
            elif call["name"] == "show_buttons":
                shown = clean_buttons(call["args"] or {})
                if isinstance(shown, list) and outcomes.get(call["id"]) != "error":  # refused: not drawn
                    reply["buttons"] = shown
            elif call["name"] == "api_action":
                a = by_call.get(call["id"])
                if not a and agent().is_instant(str(call["args"].get("method", "")).upper(), str(call["args"].get("path", ""))):
                    what = " ".join(str(call["args"].get("summary", "")).split())
                    outcome = outcomes.get(call["id"])
                    if live and outcome is None:
                        label = f"Running: {what}" if what else "Running the action…"
                    else:
                        label = f"✗ {what} (failed)" if outcome == "error" else f"✓ {what}"
                elif not a or a["status"] in ("pending", "running"):
                    continue  # the Confirm card shows it
                else:
                    label = (f"✓ {a['summary']}" if a["status"] == "done"
                             else f"✗ {a['summary']} (failed)" if a["status"] == "failed"
                             else f"Not done: {a['summary']}")
            if label and label not in reply["steps"]:
                reply["steps"].append(label)
    for item in items:  # no citations: show the pages it read and searched instead, labeled as such
        found = item.pop("_found", None)
        if found and not item.get("sources"):
            item["sources"], item["sourcesSearched"] = _top_found(found), True
    return items

