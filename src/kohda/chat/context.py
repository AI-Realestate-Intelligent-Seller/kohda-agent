"""What goes with a question besides the person's words: their notes (memory), recent chats and attached files."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import HumanMessage

from kohda.chat.about import MARK
from kohda.core.trace import traced

NOTES_MARK = "[Your memory: "
NO_NOTES = f"{NOTES_MARK}you have no notes about this person now.]"


@traced
def said_before(messages: list[Any]) -> dict[str, str]:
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


@traced
def memory_note(notes: list[dict], threads: list[dict], thread_id: str) -> str:
    """What carries over between chats: the notes kept with remember, and the titles of their recent other chats."""
    parts = []
    if notes:
        parts.append("your notes about this person (from earlier chats; id: note):\n" + "\n".join(f"- {n['id']}: {n['note']}" for n in notes))
    recent = [t["title"] for t in threads if t["id"] != thread_id][:8]
    if recent:
        parts.append("Their recent other chats with you: " + "; ".join(recent))
    return f"{NOTES_MARK}{chr(10).join(parts)}]" if parts else ""


@traced
def with_recent(block: str | None, threads: list[dict], thread_id: str) -> str:
    """The RAG memory block (relevant notes only) with the titles of their recent chats, like memory_note."""
    recent = [t["title"] for t in threads if t["id"] != thread_id][:8]
    tail = ("Their recent other chats with you: " + "; ".join(recent)) if recent else ""
    if block:
        return block[:-1] + (f"\n{tail}]" if tail else "]")
    return f"{NOTES_MARK}{tail}]" if tail else ""


ATTACHED = "[Files the person attached to this message, already uploaded:\n"


def attached_to(message: Any) -> list[dict]:
    """The files sent with a question: {name, mimeType, id}. The ids come from the note the model reads."""
    kept = message.additional_kwargs.get("attachments") or []
    note = next((b["text"] for b in message.content if isinstance(b, dict) and str(b.get("text", "")).startswith(ATTACHED)), "") \
        if isinstance(message.content, list) else ""
    ids = re.findall(r"(?m)^- .+ \([^()]*\): id ([\w:.-]+?)\]?$", note)
    return [{"name": f["name"], "mimeType": f["mimeType"], **({"id": given} if (given := f.get("id") or (ids[i] if len(ids) == len(kept) else None)) else {})}
            for i, f in enumerate(kept)]


@traced
def attachment_note(attachments: list[dict]) -> str:
    """What the model is told about files the person attached (already uploaded by the app; ids from its upload API)."""
    lines = []
    for a in attachments:
        kind = a["mimeType"].split("/", 1)[0]
        size = f"{a['size'] / 1_000_000:.1f} MB" if a.get("size") else "size unknown"
        lines.append(f"- {a['name']} ({kind}, {size}): id {a['id']}")
    return ATTACHED + "\n".join(lines) + "]"
