"""Kohda's answers as Slack messages (ported from the Hub's slack.chat.ts).

Kohda writes Markdown; Slack has its own "mrkdwn" (*bold*, _italic_, <url|links>) and no headings or tables, so
headings become bold lines and the first table a real Slack table block. A change Kohda proposes becomes an approval
card with Approve / Reject; changes that can't be taken back get a red button and an "are you sure?" popup."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

Block = dict[str, Any]

_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_DASHES = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_RULE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
_LINK = re.compile(r"\[([^\]]+)\]\(((?:https?://|/)[^\s)]+)\)")
RISKY = re.compile(r"\b(delete|remove|cancel|archive|send|email|mail|text|sms|pay|charge|refund|publish|post|"
                   r"deactivate|disconnect|merge)\b", re.I)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cells(lines: list[str]) -> list[list[str]]:
    return [[c.strip().replace("**", "").replace("__", "").replace("`", "") for c in line.strip().strip("|").split("|")]
            for line in lines if not _TABLE_DASHES.match(line)]


def _plain_table(lines: list[str]) -> str:
    rows = _cells(lines)
    widths = [min(40, max(len(r[c]) if c < len(r) else 0 for r in rows)) for c in range(len(rows[0]))] if rows else []
    return "\n".join("  ".join((r[c] if c < len(r) else "")[:40].ljust(w) for c, w in enumerate(widths)).rstrip() for r in rows)


def _inline(part: str, link: Callable[[str], str]) -> str:
    s = _esc(part)
    s = _LINK.sub(lambda m: f"<{link(m.group(2).replace('&amp;', '&'))}|{m.group(1)}>", s)
    s = re.sub(r"^#{1,6}\s+(.+)$", lambda m: "\x01" + m.group(1).replace("**", "") + "\x01", s)
    s = re.sub(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", "──────────", s)
    s = re.sub(r"^(\s*)[-*]\s+", r"\1•  ", s)
    s = re.sub(r"\*\*(.+?)\*\*", "\x01\\1\x01", s)
    s = re.sub(r"__(.+?)__", "\x01\\1\x01", s)
    s = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"_\1_", s)
    s = re.sub(r"~~(.+?)~~", r"~\1~", s)
    return s.replace("\x01", "*")


def to_mrkdwn(md: str, link: Callable[[str], str] = lambda u: u) -> str:
    out: list[str] = []
    lines = md.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r"^\s*```", line):
            code: list[str] = []
            i += 1
            while i < len(lines) and not re.match(r"^\s*```", lines[i]):
                code.append(lines[i])
                i += 1
            out.append(f"```{_esc(chr(10).join(code))}```")
        elif _TABLE_ROW.match(line):
            table = []
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                table.append(lines[i])
                i += 1
            out.append(f"```{_esc(_plain_table(table))}```")
            continue
        else:
            out.append("".join(_esc(p) if p.startswith("`") and p.endswith("`") and len(p) > 2 else _inline(p, link)
                               for p in re.split(r"(`[^`]+`)", line)))
        i += 1
    return "\n".join(out)


def _sections(text: str) -> list[Block]:
    """Slack takes at most 3000 characters a section."""
    out: list[Block] = []
    piece = ""
    for para in re.split(r"\n(?=\S)|\n\n", text):
        if piece and len(piece) + len(para) + 1 > 2900:
            out.append({"type": "section", "text": {"type": "mrkdwn", "text": piece}})
            piece = ""
        piece = f"{piece}\n{para}" if piece else para[:2900]
    if piece.strip():
        out.append({"type": "section", "text": {"type": "mrkdwn", "text": piece}})
    return out[:40]


def table_block(lines: list[str]) -> Block:
    rows = _cells(lines)[:100]
    cols = min(20, max(len(r) for r in rows))
    return {"type": "table", "rows": [[{"type": "raw_text", "text": (r[c] if c < len(r) else "")[:300] or "–"}
                                       for c in range(cols)] for r in rows]}


def text_blocks(md: str, link: Callable[[str], str] = lambda u: u, rich: bool = True) -> list[Block]:
    """rich: the first table is a real Slack table and "---" a divider; otherwise (or when Slack refuses those)
    everything is text."""
    if not rich:
        return _sections(to_mrkdwn(md, link))
    out: list[Block] = []
    text: list[str] = []
    fence = tabled = False

    def flush() -> None:
        if "".join(text).strip():
            out.extend(_sections(to_mrkdwn("\n".join(text), link)))
        text.clear()

    lines = md.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r"^\s*```", line):
            fence = not fence
        if not fence and _RULE.match(line):
            flush()
            if out and out[-1]["type"] != "divider":
                out.append({"type": "divider"})
        elif not fence and not tabled and _TABLE_ROW.match(line) and i + 1 < len(lines) and _TABLE_DASHES.match(lines[i + 1]):
            table = []
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                table.append(lines[i])
                i += 1
            flush()
            out.append(table_block(table))
            tabled = True
            continue
        else:
            text.append(line)
        i += 1
    flush()
    while out and out[-1]["type"] == "divider":
        out.pop()
    return out[:45]


def _clean(s: str) -> str:
    return re.sub(r"[<>|]", "", s)


def answer_blocks(thread_id: str, reply: dict, link: Callable[[str], str], rich: bool = True) -> list[Block]:
    """The answer: its words, its sources, and its buttons (reply buttons come back as a new question)."""
    blocks = text_blocks(reply.get("text") or "Done.", link, rich)
    extra: list[str] = []
    if reply.get("sources"):
        extra.append("Sources: " + " · ".join(f"<{s['url']}|{_clean(s.get('title') or s['url'])}>" for s in reply["sources"][:6]))
    if reply.get("references"):
        extra.append("From your knowledge: " + " · ".join(
            f"<{link(r['url'])}|[S{r['n']}] {_clean(r.get('title', ''))}>" if r.get("url") else f"[S{r['n']}] {_clean(r.get('title', ''))}"
            for r in reply["references"][:6]))
    if extra:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": t[:2900]} for t in extra]})
    buttons = (reply.get("buttons") or [])[:10]
    shown: list[Block] = []
    for i, b in enumerate(buttons):
        label = {"type": "plain_text", "text": str(b.get("label") or "Open")[:75]}
        value = str(b.get("value") or "")
        if b.get("kind") == "reply":
            shown.append({"type": "button", "action_id": f"kohda_reply_{i}", "text": label,
                          "value": json.dumps({"t": thread_id, "v": value[:1500]})})
        elif b.get("kind") == "open" and value.startswith(("/", "https://")):
            shown.append({"type": "button", "action_id": f"kohda_open_{i}", "text": label, "url": link(value)})
    if shown:
        shown[0] = {**shown[0], "style": "primary"}
    for i in range(0, len(shown), 5):
        blocks.append({"type": "actions", "elements": shown[i:i + 5]})
    plain = [b for b in buttons if b.get("kind") in ("copy", "text", "email")]
    if plain:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(
            f"*{b['label']}:* {b['value']}" for b in plain)[:2900]}]})
    return blocks


def pending_blocks(thread_id: str, pending: list[dict]) -> list[Block]:
    """Changes Kohda proposed, as an approval card: what each is, its details side by side, Approve / Reject."""
    many = len(pending) > 1
    blocks: list[Block] = [{"type": "header", "text": {"type": "plain_text",
                                                       "text": f"{len(pending)} changes need your OK" if many else "Needs your OK"}}]
    for p in pending[:10]:
        label, summary = str(p.get("label") or ""), str(p.get("summary") or "")
        head = f"*{to_mrkdwn(label or summary).replace('*', '')}*"
        if label and summary and summary != label:
            head += f"\n{to_mrkdwn(summary)}"
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": head[:2900]}})
        fields = [{"type": "mrkdwn", "text": f"*{str(k).replace('*', '')}*\n{to_mrkdwn(str(v)) or '–'}"[:1900]}
                  for k, v in (p.get("fields") or [])[:10]]
        if fields:
            blocks.append({"type": "section", "fields": fields})
    risky = any(RISKY.search(f"{p.get('label', '')} {p.get('summary', '')}") for p in pending)
    approve: Block = {"type": "button", "action_id": "kohda_confirm", "style": "danger" if risky else "primary",
                      "value": thread_id, "text": {"type": "plain_text", "text": "Approve all" if many else "Approve"}}
    if risky:
        listed = "\n".join(f"•  {to_mrkdwn(str(p.get('label') or p.get('summary'))).replace('*', '')}" for p in pending)
        approve["confirm"] = {"title": {"type": "plain_text", "text": "Are you sure?"},
                              "text": {"type": "mrkdwn", "text": f"This can't be undone:\n{listed}"[:300]},
                              "confirm": {"type": "plain_text", "text": "Yes, do it"},
                              "deny": {"type": "plain_text", "text": "Not yet"}, "style": "danger"}
    blocks.append({"type": "actions", "elements": [
        approve, {"type": "button", "action_id": "kohda_cancel", "value": thread_id, "text": {"type": "plain_text", "text": "Reject"}}]})
    return blocks


def decided_blocks(blocks: list[Block] | None, outcome: str) -> list[Block]:
    """The card after a click: its details stay, the buttons become who decided and when."""
    return [b for b in blocks or [] if b.get("type") != "actions"] + [
        {"type": "context", "elements": [{"type": "mrkdwn", "text": outcome}]}]
