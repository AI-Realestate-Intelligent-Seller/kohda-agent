"""What the HTTP routes do: ask, confirm, cancel, show a conversation, and the admin log and usage."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import anthropic
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from .agent import Ctx, clean_buttons
from .config import settings
from .api import Caller
from .skills import agent, load_all, visible
from .store import Store


# USD per million tokens: input, output, cache read, cache write (5-minute). For the admin estimate only.
RATES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4, 20, 0.2, 5),
    "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
    "claude-haiku-5-5": (0.1, 0.5, 0.01, 0.125),
}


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


class Service:
    def __init__(self, graph: Any, store: Store):
        self.graph = graph
        self.store = store

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _cfg(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": settings().max_steps * 2 + 2}

    def _ctx(self, caller: Caller, thread_id: str) -> Ctx:
        return Ctx(caller=caller, store=self.store, thread_id=thread_id, model_name=settings().model)

    async def _own(self, caller: Caller, thread_id: str) -> dict:
        row = await self.store.get_thread(caller.id, thread_id)
        if not row:
            raise KohdaError(404, "not_found", "Conversation not found.")
        return row

    async def _run(self, caller: Caller, thread_id: str, payload: Any) -> None:
        try:
            await self.graph.ainvoke(payload, self._cfg(thread_id), context=self._ctx(caller, thread_id))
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
        s = settings()
        return {"enabled": bool(s.anthropic_api_key), "name": agent().name, "dailyLimit": s.daily_limit,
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

    async def ask(self, caller: Caller, text: str, thread_id: str | None, attachments: list[dict] | None = None) -> dict:
        s = settings()
        text = text.strip()
        if not text:
            raise KohdaError(400, "bad_request", "Type a question first.")
        if len(text) > 4000:
            raise KohdaError(400, "bad_request", "That's too long. Keep it under 4000 characters.")
        if not s.anthropic_api_key:
            raise KohdaError(503, "assistant_off", f"{agent().name} isn't set up yet (no Anthropic key).")
        if await self.store.questions_today(caller.id) >= s.daily_limit:
            raise KohdaError(429, "daily_limit", f"You've reached today's {s.daily_limit} questions. Try again tomorrow.")

        if thread_id:
            await self._own(caller, thread_id)
            state = await self.graph.aget_state(self._cfg(thread_id))
            asked = sum(1 for m in state.values.get("messages", []) if isinstance(m, HumanMessage))
            if asked >= s.max_questions:
                raise KohdaError(409, "thread_full", "This conversation is full. Start a new chat.")
            if state.interrupts:
                # A change was waiting for Confirm and they asked something else: it doesn't happen.
                await self.store.move(thread_id, "pending", "expired", "Not confirmed: asked something else instead.")
                await self._run(caller, thread_id, Command(resume={"decision": "expire"}))
            else:
                await self._close_open_calls(thread_id, "Not run: the conversation moved on.")
        else:
            thread_id = await self.store.create_thread(caller, short_title(text))

        await self.store.add_usage(thread_id, caller, None, 1, {})
        zone = agent().timezone
        when = datetime.now(ZoneInfo(zone)).strftime("%a %b %-d %Y, %-I:%M %p")
        place = zone.rsplit("/", 1)[-1].replace("_", " ")
        memory = memory_note(await self.store.notes(caller.id), await self.store.list_threads(caller.id), thread_id)
        question = HumanMessage(
            id=f"q{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}",
            content=[
                {"type": "text", "text": f"[{when} {place} time. Asked by {caller.name} ({caller.role}, {caller.email}).]"},
                *([{"type": "text", "text": memory}] if memory else []),
                *([{"type": "text", "text": attachment_note(attachments)}] if attachments else []),
                {"type": "text", "text": text},
            ],
            # Shown on the person's chat bubble; the model reads the note above.
            additional_kwargs={"attachments": [{"name": a["name"], "mimeType": a["mimeType"]} for a in attachments or []]},
        )
        await self._run(caller, thread_id, {"messages": [question]})
        return await self.thread(caller, thread_id)

    async def confirm(self, caller: Caller, thread_id: str) -> dict:
        await self._own(caller, thread_id)
        claimed = await self.store.move(thread_id, "pending", "running")
        if not claimed:
            raise KohdaError(409, "nothing_pending", "Nothing is waiting for your confirmation.")
        await self._run(caller, thread_id, Command(resume={"decision": "confirm"}))
        return await self.thread(caller, thread_id)

    async def cancel(self, caller: Caller, thread_id: str) -> dict:
        await self._own(caller, thread_id)
        if await self.store.move(thread_id, "pending", "cancelled", "Cancelled by the person."):
            await self._run(caller, thread_id, Command(resume={"decision": "cancel"}))
        return await self.thread(caller, thread_id)

    async def delete(self, caller: Caller, thread_id: str, checkpointer: Any) -> dict:
        await self._own(caller, thread_id)
        await self.store.move(thread_id, "pending", "cancelled", "Chat deleted before it was confirmed.")
        await checkpointer.adelete_thread(thread_id)
        await self.store.delete_thread(thread_id)
        return {"deleted": True}

    # ---------------------------------------------------------------- admin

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
                 "output": int(r["output"] or 0), "cacheRead": int(r["cache_read"] or 0), "cacheWrite": int(r["cache_write"] or 0)}
            p["cost"] = (p["input"] * rate[0] + p["output"] * rate[1] + p["cacheRead"] * rate[2] + p["cacheWrite"] * rate[3]) / 1e6 if rate else None
            people.append(p)
        people.sort(key=lambda p: (-(p["cost"] or 0), -p["questions"]))
        return {
            "days": days, "model": s.model, "enabled": bool(s.anthropic_api_key), "people": people,
            "totals": {"questions": sum(p["questions"] for p in people), "actionsRun": await self.store.actions_run(days),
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


def memory_note(notes: list[dict], threads: list[dict], thread_id: str) -> str:
    """What carries over between chats: the notes kept with remember, and the titles of their recent other chats."""
    parts = []
    if notes:
        parts.append("Your notes about this person (from earlier chats; id: note):\n" + "\n".join(f"- {n['id']}: {n['note']}" for n in notes))
    recent = [t["title"] for t in threads if t["id"] != thread_id][:8]
    if recent:
        parts.append("Their recent other chats with you: " + "; ".join(recent))
    return f"[{chr(10).join(parts)}]" if parts else ""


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
    parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return "\n\n".join(p for p in parts if p.strip())


def _iso_from_id(message_id: str | None) -> str | None:
    m = re.match(r"^q(\d{13})-", message_id or "")
    return datetime.fromtimestamp(int(m.group(1)) / 1000).astimezone().isoformat() if m else None


def present(messages: list[Any], actions: list[dict], is_staff: bool) -> list[dict]:
    by_call = {a["tool_call_id"]: a for a in actions}
    failed = {m.tool_call_id for m in messages if isinstance(m, ToolMessage) and m.status == "error"}
    items: list[dict] = []
    at: str | None = None
    for m in messages:
        if isinstance(m, HumanMessage):
            at = _iso_from_id(m.id) or at
            blocks = m.content if isinstance(m.content, list) else [{"type": "text", "text": m.content}]
            texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            item = {"role": "user", "text": texts[-1] if texts else "", "at": at}
            if m.additional_kwargs.get("attachments"):
                item["files"] = m.additional_kwargs["attachments"]
            items.append(item)
            continue
        if not isinstance(m, AIMessage):
            continue
        reply = items[-1] if items and items[-1]["role"] == "assistant" else None
        if reply is None:
            reply = {"role": "assistant", "text": "", "steps": [], "at": at}
            items.append(reply)
        said = _text(m.content).strip()
        if said:
            reply["text"] = f"{reply['text']}\n\n{said}" if reply["text"] else said
        for call in m.tool_calls:
            label = None
            if call["name"] == "api_read":
                found = next((s for s in visible(is_staff) if s.allows("GET", re.split(r"[?#]", str(call["args"].get("path", "")))[0])), None)
                label = f"Checked {found.title}" if found else "Looked something up"
            elif call["name"] in ("remember", "forget"):
                label = "Saved to memory" if call["name"] == "remember" else "Removed from memory"
            elif call["name"] == "show_buttons":
                shown = clean_buttons(call["args"] or {})
                if isinstance(shown, list):
                    reply["buttons"] = shown
            elif call["name"] == "api_action":
                a = by_call.get(call["id"])
                if not a and agent().is_instant(str(call["args"].get("method", "")).upper(), str(call["args"].get("path", ""))):
                    what = " ".join(str(call["args"].get("summary", "")).split())
                    label = f"✗ {what} (failed)" if call["id"] in failed else f"✓ {what}"
                elif not a or a["status"] in ("pending", "running"):
                    continue  # the Confirm card shows it
                else:
                    label = (f"✓ {a['summary']}" if a["status"] == "done"
                             else f"✗ {a['summary']} (failed)" if a["status"] == "failed"
                             else f"Not done: {a['summary']}")
            if label and label not in reply["steps"]:
                reply["steps"].append(label)
    return items

