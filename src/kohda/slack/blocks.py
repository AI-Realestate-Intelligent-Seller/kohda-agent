"""Kohda's answers as Slack messages (ported from the Hub's slack.chat.ts).

Kohda writes Markdown; Slack has its own "mrkdwn" (*bold*, _italic_, <url|links>) and no headings or tables, so
headings become bold lines and the first table a real Slack table block. A change Kohda proposes becomes an approval
card with Approve / Reject; changes that can't be taken back get a red button and an "are you sure?" popup."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

from kohda.coding.plan import questions_in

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


def _gmail(b: dict) -> str:
    """Gmail's own page for a new email, filled in; "" when its words are too long for a Slack button's link."""
    url = "https://mail.google.com/mail/?" + urlencode({"view": "cm", "fs": "1", "to": b.get("to") or "", "su": b.get("subject") or "",
                                                         "body": str(b.get("value") or "")}, quote_via=quote)
    return url if len(url) <= 3000 else ""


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
        elif b.get("kind") == "email":  # Slack buttons open web pages only: a ready email in Gmail
            url = _gmail(b)
            shown.append({"type": "button", "action_id": f"kohda_open_{i}", "text": label, "url": url or _gmail({**b, "value": ""})})
        elif b.get("kind") == "ask":  # opens a popup with one box
            shown.append({"type": "button", "action_id": f"kohda_ask_{i}", "text": label,
                          "value": _asked(thread_id, [value], str(b.get("label") or ""))})
    ask = reply.get("ask") or {}
    if ask.get("questions"):
        blocks += _sections("\n".join(
            f"{n}. {_esc(q['question'])}" + (f"\n_{_esc(' · '.join(q['options']))}_" if q.get("options") else "")
            for n, q in enumerate(ask["questions"], 1)))
        shown.append({"type": "button", "action_id": "kohda_ask_all", "text": {"type": "plain_text", "text": "Answer"},
                      "value": _asked(thread_id, [q["question"] for q in ask["questions"]])})
        if ask.get("skip"):
            shown.append({"type": "button", "action_id": "kohda_reply_skip", "text": {"type": "plain_text", "text": ask["skip"][:75]},
                          "value": json.dumps({"t": thread_id, "v": ask["skip"]})})
    if shown:
        shown[0] = {**shown[0], "style": "primary"}
    for i in range(0, len(shown), 5):
        blocks.append({"type": "actions", "elements": shown[i:i + 5]})
    plain = [b for b in buttons if b.get("kind") in ("copy", "text") or (b.get("kind") == "email" and not _gmail(b))]
    if plain:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(
            f"*{b['label']}:* {b['value']}" for b in plain)[:2900]}]})
    return blocks


def _asked(thread_id: str, questions: list[str], label: str = "") -> str:
    """A question button's value: what its popup asks. Slack takes 2000 characters, so long questions are cut there."""
    for size in (300, 200, 120):
        value = json.dumps({"t": thread_id, "l": label, "q": [q[:size] for q in questions]}, ensure_ascii=False)
        if len(value) <= 2000:
            break
    return value[:2000]


def _whole(label: str, value: str) -> bool:
    """A value shown on its own, exactly as it is: SQL, a request, or anything long."""
    return label.strip().lower() in ("sql", "request") or len(value) > 500


def _code(value: str) -> list[Block]:
    return [{"type": "rich_text", "elements": [{"type": "rich_text_preformatted", "elements": [
        {"type": "text", "text": value[i:i + 2900]}]}]} for i in range(0, len(value), 2900)]


def pending_blocks(thread_id: str, pending: list[dict], too_long_note: str = "Open this chat in Kohda to approve it.") -> list[Block]:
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
        fields = [(str(k).replace("*", ""), str(v)) for k, v in p.get("fields") or []]
        short = [{"type": "mrkdwn", "text": f"*{_esc(k)}*\n{to_mrkdwn(v) or '–'}"} for k, v in fields if not _whole(k, v)]
        blocks += [{"type": "section", "fields": short[i:i + 10]} for i in range(0, len(short), 10)]
        for k, v in fields:
            if _whole(k, v):
                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{_esc(k)}*"}})
                blocks += _code(v)
    risky = any(RISKY.search(f"{p.get('label', '')} {p.get('summary', '')}") for p in pending)
    approve: Block = {"type": "button", "action_id": "kohda_confirm", "style": "danger" if risky else "primary",
                      "value": thread_id, "text": {"type": "plain_text", "text": "Approve all" if many else "Approve"}}
    if risky:
        listed = "\n".join(f"•  {to_mrkdwn(str(p.get('label') or p.get('summary'))).replace('*', '')}" for p in pending)
        approve["confirm"] = {"title": {"type": "plain_text", "text": "Are you sure?"},
                              "text": {"type": "mrkdwn", "text": f"This can't be undone:\n{listed}"[:300]},
                              "confirm": {"type": "plain_text", "text": "Yes, do it"},
                              "deny": {"type": "plain_text", "text": "Not yet"}, "style": "danger"}
    if too_long := len(pending) > 10 or len(blocks) > 48:  # nobody approves what they can't read
        blocks = [*blocks[:47], {"type": "section", "text": {"type": "mrkdwn",
                  "text": f"This is too long to show in full here. {too_long_note}"}}]
    blocks.append({"type": "actions", "elements": [
        *([] if too_long else [approve]), {"type": "button", "action_id": "kohda_cancel", "value": thread_id, "text": {"type": "plain_text", "text": "Reject"}}]})
    return blocks


def decided_blocks(blocks: list[Block] | None, outcome: str) -> list[Block]:
    """The card after a click: its details stay, the buttons become who decided and when."""
    return [b for b in blocks or [] if b.get("type") != "actions"] + [
        {"type": "context", "elements": [{"type": "mrkdwn", "text": outcome}]}]


# ---------------------------------------------------------------- coding tasks

STEPS = ("Plan", "Build", "Review", "Merge")
_AT = {"planning": 0, "plan_ready": 0, "building": 1, "ready": 2, "merged": 4}
STATUS = {"planning": "writing the plan", "plan_ready": "plan ready", "building": "building", "ready": "ready to review",
          "merged": "merged", "rejected": "rejected", "failed": "stopped", "cancelled": "cancelled"}
CHECKS = {"passed": ":white_check_mark: Checks passed", "failed": ":x: Checks failed", "waiting": ":hourglass_flowing_sand: Checks running"}


def headline(task: Any) -> str:
    """The card in one line: Slack's notification."""
    news = {"plan_ready": "The plan is ready", "ready": "Ready to review", "failed": "Stopped", "merged": "Merged"}
    return f"{news.get(task.status, STATUS.get(task.status, task.status).capitalize())}: #{task.number} {task.title}"


def _progress(task: Any) -> str:
    at = _AT.get(task.status)
    if at is None:  # stopped, rejected or cancelled: how far it got
        at = 2 if task.head_sha or task.status == "rejected" else 1 if task.plan else 0
        now = ":x:"
    else:
        now = ":large_blue_circle:" if task.status in ("plan_ready", "ready") else ":hourglass_flowing_sand:"
    return "  ›  ".join(f":white_check_mark: {s}" if i < at else f"{now} *{s}*" if i == at else s for i, s in enumerate(STEPS))


def _excerpt(md: str, most: int = 2400) -> list[Block]:
    text = md.strip()
    if len(text) > most:
        text = text[:most].rsplit("\n", 1)[0].rstrip()
        text += ("\n```" if len(re.findall(r"^\s*```", text, re.M)) % 2 else "") + "\n\n_The rest is in Kohda._"
    return _sections(to_mrkdwn(text))


def button(action: str, label: str, value: str = "", *, url: str = "", style: str = "", sure: str = "") -> Block:
    out: Block = {"type": "button", "action_id": action, "text": {"type": "plain_text", "text": label[:75]}}
    if value:
        out["value"] = value
    if url:
        out["url"] = url
    if style:
        out["style"] = style
    if sure:
        out["confirm"] = {"title": {"type": "plain_text", "text": "Are you sure?"}, "text": {"type": "mrkdwn", "text": sure[:300]},
                          "confirm": {"type": "plain_text", "text": label[:30]}, "deny": {"type": "plain_text", "text": "Not yet"},
                          **({"style": "danger"} if style == "danger" else {})}
    return out


def card_blocks(thread_id: str, task: Any, page: str, extras: dict, note: str = "", buttons: bool = True) -> list[Block]:
    """A coding task's live card: how far it is, what it's doing or made, and the buttons for what comes next."""
    value = json.dumps({"t": thread_id, "p": task.project_id, "k": task.id})
    blocks: list[Block] = [{"type": "section", "text": {
        "type": "mrkdwn", "text": f"*<{page}|#{task.number} {_clean(_esc(task.title))}>*\n{_progress(task)}"}}]
    lines: list[str] = []
    last = str(task.log[-1]["text"]) if task.log else ""
    if task.status in ("planning", "building"):
        lines.append(f"{_esc(last)[:500] or 'Working on it'}…")
    elif task.status == "plan_ready":
        blocks += _excerpt(task.plan or "")
    elif task.status == "ready":
        blocks += _excerpt(task.summary or "")
        files = len(task.files) + sum(len(x.get("files") or []) for x in task.extra)
        pulls = [(task.pr_number, task.pr_url)] + [(x.get("prNumber"), x.get("prUrl")) for x in task.extra]
        facts = [f"{files} file{'' if files == 1 else 's'} changed"] if files else []
        facts += [f"<{url}|Pull request #{n}>" for n, url in pulls if n and url]
        facts += [x for x in (CHECKS.get((extras.get("checks") or {}).get("state", "")),
                              "The preview link works for one hour" if (extras.get("preview") or {}).get("url") else "") if x]
        lines += ["  ·  ".join(facts), _esc(extras.get("database") or "")]
    elif task.status == "failed":
        lines.append(f":warning: {_esc(task.error or 'It stopped. See the project page.')[:1000]}")
    elif task.status == "merged":
        lines.append(f"{_esc(last)[:500] or 'Merged'}.")
    elif task.status == "rejected":
        lines.append("Rejected. Nothing was merged.")
    elif task.status == "cancelled":
        lines.append("Cancelled. Nothing was changed.")
    lines.append(_esc(note)[:300])
    if any(lines):
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": t} for t in lines if t]})

    def act(action: str, label: str, **more: str) -> Block:
        return button(f"kohda_task_{action}", label, value, **more)

    row: list[Block] = []
    preview = extras.get("preview") or {}
    if task.status == "ready" and str(preview.get("url") or "").startswith("http"):
        row.append(button("kohda_open_preview", "Open preview", url=preview["url"]))
    if buttons and task.status == "plan_ready":
        if questions_in(task.plan):
            row += [act("answer", "Answer its questions", style="primary"), act("build", "Build with its assumptions")]
        else:
            row.append(act("build", "Build it", style="primary"))
        row.append(act("replan", "Change the plan"))
    if buttons and task.status == "ready":
        failed = (extras.get("checks") or {}).get("state") == "failed"
        row += [act("approve", "Approve and merge", style="primary",
                    sure=("*Some checks failed.* " if failed else "") + f"This merges #{task.number} into {_esc(task.base_branch)}."
                    + (f" {_esc(extras['database'])}" if extras.get("database") else "")
                    + (" Then the project and everything Kohda kept of it is deleted. This can't be undone." if task.ends_project else "")),
                act("changes", "Ask for changes"),
                act("reject", "Reject", style="danger", sure="This closes the pull request and deletes its branch.")]
    if buttons and task.status in ("planning", "plan_ready", "building"):
        row.append(act("cancel", "Cancel", sure="This stops the task. Nothing is changed in the code."))
    row.append(button("kohda_open_task", "Open in Kohda", url=page))
    blocks.append({"type": "actions", "elements": row})
    return blocks


def form(callback: str, title: str, label: str, submit: str, data: dict, hint: str = "") -> Block:
    """A popup with one text box; what's typed comes back to /slack/actions as a view_submission (typed_in reads it)."""
    return {"type": "modal", "callback_id": callback, "private_metadata": json.dumps(data),
            "title": {"type": "plain_text", "text": title[:24]}, "submit": {"type": "plain_text", "text": submit[:24]},
            "close": {"type": "plain_text", "text": "Close"},
            "blocks": [{"type": "input", "block_id": "text", "label": {"type": "plain_text", "text": label}, "element": {
                "type": "plain_text_input", "action_id": "text", "multiline": True, "min_length": 3, "max_length": 3000,
                **({"placeholder": {"type": "plain_text", "text": hint[:150]}} if hint else {})}}]}


def questions_form(callback: str, title: str, questions: list[str], data: dict, *, optional: bool = False) -> Block:
    """A popup with a box for each question (answers_in reads them). `optional`: any of them may stay empty."""
    return {"type": "modal", "callback_id": callback, "private_metadata": json.dumps(data, ensure_ascii=False)[:3000],
            "title": {"type": "plain_text", "text": title[:24]}, "submit": {"type": "plain_text", "text": "Send"},
            "close": {"type": "plain_text", "text": "Close"},
            "blocks": [{"type": "input", "block_id": f"q{i}", "optional": optional, "label": {"type": "plain_text", "text": q[:1900]},
                        "element": {"type": "plain_text_input", "action_id": "text", "multiline": True, "max_length": 3000}}
                       for i, q in enumerate(questions)]}


def answers_in(view: dict, count: int) -> list[str]:
    values = (view.get("state") or {}).get("values") or {}
    return [str(((values.get(f"q{i}") or {}).get("text") or {}).get("value") or "").strip() for i in range(count)]


def answers_said(questions: list[str], answers: list[str], label: str = "") -> str:
    """The answers as the person's next message, like the web chat writes them (web/src/features/chat/QuestionsForm.tsx)."""
    if label:
        return f"{label}: {answers[0]}"
    return answers[0] if len(questions) == 1 else "\n\n".join(
        f"{q}\n{a or '(no answer: use your best assumption)'}" for q, a in zip(questions, answers, strict=True))


def typed_in(view: dict) -> str:
    return str(((((view.get("state") or {}).get("values") or {}).get("text") or {}).get("text") or {}).get("value") or "").strip()
