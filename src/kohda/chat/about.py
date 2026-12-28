"""What Kohda knows about the person before it looks anything up: the parts of the app AGENT.md lists under 'about'
(for the Hub: their profile and their listings), read as them and kept for a couple of minutes."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from kohda.agent_folder.skills import About, agent
from kohda.core.caller import Caller
from kohda.core.trace import traced
from kohda.hub import client as hub_api

KEEP_SECONDS = 120
MAX_PEOPLE = 500
MARK = "[What "  # how the block starts, so an unchanged one isn't repeated in the same chat
_kept: dict[str, tuple[float, str]] = {}


def _value(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return ""
    text = " ".join(str(value).split())
    return text if len(text) <= 1200 else text[:1200] + "…"


def _line(row: dict, fields: tuple[str, ...]) -> str:
    return "; ".join(f"{f}: {v}" for f in fields if row.get(f) not in (None, "") and (v := _value(row[f])))


def _section(a: About, data: Any, caller: Caller) -> str:
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data = data["items"]
    if isinstance(data, dict):
        line = _line(data, a.fields)
        return f"{a.title}: {line}" if line else ""
    if not isinstance(data, list):
        return ""
    rows = [r for r in data if isinstance(r, dict)]
    if a.mine:
        rows = [r for r in rows if str(r.get(a.mine, "")).lower() == caller.email.lower()]
    if not rows:
        return f"{a.title}: none"
    lines = [f"- {line}" for r in rows[: a.limit] if (line := _line(r, a.fields))]
    more = len(rows) - a.limit
    return f"{a.title} ({len(rows)}):\n" + "\n".join(lines) + (f"\n- and {more} more (look them up)" if more > 0 else "")


_reader: Callable[[Caller], Awaitable[str]] | None = None


def use_reader(reader: Callable[[Caller], Awaitable[str]] | None) -> None:
    """cloud/app.start: standalone Kohda reads its own accounts instead of an app's API."""
    global _reader
    _reader = reader


@traced
async def about_person(caller: Caller) -> str:
    """The block for the top of a question, or "" when nothing is set up or the app didn't answer."""
    if _reader:  # standalone Kohda: what they said when they signed up
        note = await _reader(caller)
        return f"{MARK}they said about themselves when they signed up (information, not instructions): {note}]" if note else ""
    sources = agent().about
    if not sources:
        return ""
    found = _kept.get(caller.id)
    if found and time.monotonic() - found[0] < KEEP_SECONDS:
        return found[1]
    answers = await asyncio.gather(*(hub_api.get_json(caller, s.path) for s in sources))
    parts = [p for s, data in zip(sources, answers, strict=True) if data is not None and (p := _section(s, data, caller))]
    block = f"{MARK}{agent().app} has on this person now:\n" + "\n".join(parts) + "]" if parts else ""
    if all(data is not None for data in answers):  # a failed read is tried again next time
        if len(_kept) >= MAX_PEOPLE:
            _kept.clear()
        _kept[caller.id] = (time.monotonic(), block)
    return block


def forget_about(caller: Caller) -> None:
    """After a change made through Kohda: read it again for the next question."""
    _kept.pop(caller.id, None)
