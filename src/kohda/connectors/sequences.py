"""Follow-up emails from the person's own Gmail (sequences/service.py): start some after Confirm, see them, stop them."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from kohda.cloud.models import now
from kohda.connectors.google import EMAIL
from kohda.connectors.http import ToolError, text
from kohda.sequences import service

MAX_EMAILS, MAX_DAY, MAX_BODY = 8, 90, 5_000
BLANK = re.compile(r"\{\{.*?\}\}|\[[^\]\n]*\b(?:name|address|phone|link|date|your|insert)\b[^\]\n]*\]", re.I)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "sequence_start",
        "description": "Start follow-up emails: a few emails to ONE person, sent by themselves on their days from the person's "
        "own Gmail, in one conversation. Use it when they ask for a follow-up sequence, a drip, or to keep following up. Nothing "
        "happens yet: they see every email's words and day on one Confirm card, and approve them all at once. It stops by itself "
        "when that person replies or unsubscribes. Unless they say otherwise: four emails, on days 1, 3, 7 and 14 (day 1 is the "
        "start). Write the finished words: no blanks to fill in, each email short and adding something new, signed with their "
        "name and, when it offers something, their business and its postal address (the law asks for it; ask if you don't know "
        "it). Kohda adds the unsubscribe link itself. For one email use gmail_send.",
        "input_schema": {"type": "object", "properties": {
            "to": {"type": "string", "description": "One person's email address"},
            "subject": {"type": "string", "description": "Of the first email; the others are replies in the same conversation"},
            "emails": {"type": "array", "minItems": 1, "maxItems": MAX_EMAILS, "items": {"type": "object", "properties": {
                "day": {"type": "integer", "minimum": 1, "maximum": MAX_DAY}, "body": {"type": "string", "description": "Plain text"}},
                "required": ["day", "body"]}},
            "start": {"type": "string", "description": "When day 1's email goes, ISO 8601 with its offset; the others go at the same "
                      "time of day. Leave it out to start right after Confirm; late in the evening, suggest the next morning."},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card: who, how many emails, over how long"}},
            "required": ["to", "subject", "emails", "summary"]},
    },
    {
        "name": "sequence_list",
        "description": "The person's follow-up emails: who gets them, what was sent, when the next one goes, and why one ended "
        "(replied, unsubscribed, bounced, stopped, failed) or is held up. From all their Gmail accounts.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "sequence_stop",
        "description": "Stop the follow-up emails to one person (the id from sequence_list). Nothing happens yet: they see a Confirm "
        "card. What was already sent stays sent.",
        "input_schema": {"type": "object", "properties": {
            "id": {"type": "string"}, "to": {"type": "string", "description": "Who gets them, as in sequence_list"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}}, "required": ["id", "to", "summary"]},
    },
]


def _start_time(value: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return when if when.tzinfo else None


def _check_start(args: dict) -> str | None:
    if not EMAIL.match(str(args.get("to") or "").strip()):
        return "Give one person's email address."
    if not str(args.get("subject") or "").strip():
        return "Give the first email a subject."
    emails = args.get("emails")
    if not isinstance(emails, list) or not 1 <= len(emails) <= MAX_EMAILS or not all(isinstance(e, dict) for e in emails):
        return f"Give 1 to {MAX_EMAILS} emails, each with its day and body."
    days = [e.get("day") for e in emails]
    if not all(isinstance(d, int) and 1 <= d <= MAX_DAY for d in days) or any(b <= a for a, b in zip(days, days[1:], strict=False)):
        return f"Days go up from one email to the next, from 1 to {MAX_DAY}."
    for n, e in enumerate(emails, 1):
        body = str(e.get("body") or "").strip()
        if not body or len(body) > MAX_BODY:
            return f"Email {n} needs a body of at most {MAX_BODY} characters."
        if blank := BLANK.search(f"{args['subject']}\n{body}"):
            return f"Email {n} still has a blank to fill in: {blank[0][:60]}. Write the real words, or ask for them."
    if args.get("start"):
        when = _start_time(args["start"])
        if not when:
            return "start must be ISO 8601 with its offset, like 2027-01-05T09:00:00-06:00."
        if not now() - timedelta(days=1) < when < now() + timedelta(days=MAX_DAY):
            return f"start must be from today to {MAX_DAY} days ahead."
    return None


async def sequence_start(caller: Any, args: dict) -> tuple[bool, str]:
    try:
        s = await service.start(caller, args, str(args["call"]))
    except ToolError as e:
        return False, str(e)
    return True, text({"started": True, "to": s.to_email, "emails": len(s.emails), "first email goes": s.due_at.isoformat(),
                       "stops when": "they reply or unsubscribe, or the person asks you to stop it"})


async def sequence_list(caller: Any, args: dict) -> str:
    ws, _, user = caller.id.partition(":")
    found = await service.repo().mine(ws, user)
    return text([{"id": s.id, "to": s.to_email, "from": s.account, "subject": s.subject, "status": s.status, "note": s.note or None,
                  "sent": f"{len(s.sent)} of {len(s.emails)}", "last sent": s.sent[-1]["at"] if s.sent else None,
                  "next email goes": s.due_at.isoformat() if s.status == "active" else None} for s in found]) if found else "No follow-up emails yet."


async def sequence_stop(caller: Any, args: dict) -> tuple[bool, str]:
    ws, _, user = caller.id.partition(":")
    try:
        s = next((s for s in await service.repo().mine(ws, user) if s.id == args["id"]), None)
        if not s or s.to_email != str(args["to"]).strip().lower():  # the card named another person
            return False, "Nothing was stopped: no such follow-up emails to that person. Look them up again (sequence_list)."
        if not await service.repo().end(s.id, "stopped", "Stopped by the sender."):
            return True, text({"already ended": s.status, "to": s.to_email})
    except ToolError as e:
        return False, str(e)
    return True, text({"stopped": True, "to": s.to_email, "already sent": len(s.sent)})


def _check_stop(args: dict) -> str | None:
    return None if args.get("id") and args.get("to") else "Give the id and who gets them, from sequence_list."


def card(args: dict) -> dict:
    """The Confirm card: each email on its own, with its day."""
    return {"account": args.get("account"), "to": args.get("to"), "subject": args.get("subject"), "start": args.get("start") or "Right after you confirm",
            **{f"Email {n}, day {e.get('day')}": e.get("body") for n, e in enumerate(args.get("emails") or [], 1)},
            "stops": "When they reply or unsubscribe. Every email has an unsubscribe link."}


ANY_ACCOUNT = {"sequence_list", "sequence_stop"}  # they look at every Gmail account's
READS = {"sequence_list": sequence_list}
CHANGES = {"sequence_start": ("Start follow-up emails", sequence_start, _check_start),
           "sequence_stop": ("Stop follow-up emails", sequence_stop, _check_stop)}
APP_OF = dict.fromkeys(("sequence_start", "sequence_list", "sequence_stop"), "gmail")


def tools_for(app: str) -> list[dict[str, Any]]:
    return TOOLS if app == "gmail" else []
