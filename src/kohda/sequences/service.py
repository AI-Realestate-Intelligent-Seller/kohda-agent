"""Follow-up emails: a few emails to one person, all approved at once, sent from the sender's own Gmail on their days and in
one conversation. Each email has an unsubscribe link.

Before each follow-up Kohda looks in Gmail: a reply (or any newer email from that person) ends the sequence. Several Kohda
servers can run this: the database hands each email to one of them. If a send ended without an answer (a timeout, a
restart), Kohda looks in the Sent mail first, so nobody gets the same email twice."""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

from kohda.cloud.models import new_id, now
from kohda.connectors import google
from kohda.connectors.http import ToolError, call, fail
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.sequences.repository import Sequence, SequenceRepo

log = logging.getLogger("kohda.sequences")

EVERY = 30  # seconds between looks for emails that are due
LEASE = timedelta(minutes=5)  # one server works on one email this long at most; Gmail's calls end well before
RETRY = timedelta(hours=1)
GIVE_UP = timedelta(days=7)  # an email this late is no longer sent
LATE = timedelta(hours=12)  # later than this, the next ones move too, so they don't arrive on top of each other
MARK = "X-Kohda-Email"  # which email of which sequence, to find it again in the Sent mail

_repo: SequenceRepo | None = None
_loop: asyncio.Task | None = None


def use(repo: SequenceRepo | None) -> None:
    global _repo
    _repo = repo


def repo() -> SequenceRepo:
    if _repo is None:
        raise ToolError("Follow-up emails aren't available on this Kohda.")
    return _repo


def unsubscribe_url(token: str) -> str:
    return f"{settings().public_url.rstrip('/')}/unsubscribe/{token}"


def public() -> bool:
    """The unsubscribe links work for everyone. A Kohda on someone's computer (often on the live database) never sends."""
    return settings().public_url.startswith("https://")


async def start(caller: Any, args: dict, action_id: str) -> Sequence:
    """Confirmed: the first email goes at `start` (default: now), the others on their days counted from it."""
    if not public():
        raise ToolError("Nothing was started: this Kohda has no public https address, so the unsubscribe links wouldn't work.")
    ws, _, user = caller.id.partition(":")
    to = str(args["to"]).strip().lower()
    if was := await repo().by_action(action_id):  # the same card again
        return was
    if await repo().unsubscribed(ws, to):
        raise ToolError(f"Nothing was started: {to} unsubscribed from these emails.")
    emails = [{"day": int(e["day"]), "body": str(e["body"]).strip()} for e in args["emails"]]
    first = max(datetime.fromisoformat(args["start"]), now()) if args.get("start") else now()
    made = Sequence(id=new_id("seq"), workspace_id=ws, user_id=user, action_id=action_id, sender_name=caller.name,
                    account=str(args.get("account") or ""), to_email=to, subject=" ".join(str(args["subject"]).split())[:200], emails=emails,
                    token=secrets.token_urlsafe(18), due_at=first + timedelta(days=emails[0]["day"] - 1))
    if not await repo().add(made):
        if was := await repo().by_action(action_id):
            return was
        raise ToolError(f"Nothing was started: {to} is already getting follow-up emails from them. Stop those first (sequence_stop).")
    return made


# ---- sending

def _caller(s: Sequence) -> Caller:
    return Caller(id=f"{s.workspace_id}:{s.user_id}", name=s.sender_name, email=s.account, role="")


def _heads(message: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in (message.get("payload") or {}).get("headers", [])}


async def _gmail(s: Sequence, path: str, what: str, params: list[tuple[str, str]]) -> dict | None:
    """A look in their Gmail; None when it isn't there (any more)."""
    res = await call(_caller(s), "gmail", "GET", f"{google.GMAIL}/{path}", account=s.account or None, params=params)
    if res.status_code == 404:
        return None
    if res.status_code != 200:
        raise fail(res, what)
    return res.json()


async def _already_sent(s: Sequence) -> dict | None:
    """The email whose send ended without an answer, if it did go out."""
    assert s.sending_at
    after = int((s.sending_at - timedelta(minutes=5)).timestamp())
    found = await _gmail(s, "messages", "Looking in the Sent mail", [("q", f"in:sent to:{s.to_email} after:{after}"), ("maxResults", "20")])
    for m in (found or {}).get("messages", []):
        got = await _gmail(s, f"messages/{m['id']}", "Looking in the Sent mail", [("format", "metadata"), ("metadataHeaders", MARK)])
        if got and _heads(got).get(MARK.lower()) == f"{s.id}:{len(s.sent)}":
            return {"id": got["id"], "threadId": got["threadId"]}
    return None


async def _answer(s: Sequence) -> tuple[str, str] | None:
    """Why no more should go: (status, note), or None when they haven't answered."""
    thread = await _gmail(s, f"threads/{s.sent[-1]['thread']}", "Looking for a reply",
                          [("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Auto-Submitted")])
    if thread is None:
        return "stopped", "The conversation was deleted in Gmail."
    away = set()  # automatic answers ("I'm out of office") aren't a reply
    for m in thread.get("messages", []):
        if {"SENT", "DRAFT"} & set(m.get("labelIds") or []):
            continue
        heads = _heads(m)
        if any(w in heads.get("from", "").lower() for w in ("mailer-daemon", "postmaster@")):
            return "bounced", "Their mail server sent the email back."
        if heads.get("auto-submitted", "no").lower().startswith("auto"):
            away.add(m["id"])
            continue
        return "replied", ""
    if s.to_email != s.account.lower():  # they may have written a new email instead
        after = int(datetime.fromisoformat(s.sent[0]["at"]).timestamp())
        found = await _gmail(s, "messages", "Looking for a reply", [("q", f"from:{s.to_email} after:{after}"), ("maxResults", "10")])
        if any(m["id"] not in away for m in (found or {}).get("messages", [])):
            return "replied", ""
    return None


async def _send(s: Sequence) -> dict:
    n, link = len(s.sent), unsubscribe_url(s.token)
    subject = s.subject if n == 0 or s.subject.lower().startswith("re:") else f"Re: {s.subject}"
    mail = await google._email(_caller(s), {
        "to": [s.to_email], "subject": subject, "account": s.account or None, "reply_to": s.sent[-1]["id"] if n else None,
        "body": f"{s.emails[n]['body']}\n\n--\nDon't want these emails? Unsubscribe: {link}"},
        {"List-Unsubscribe": f"<{link}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click", MARK: f"{s.id}:{n}"})
    res = await call(_caller(s), "gmail", "POST", f"{google.GMAIL}/messages/send", account=s.account or None, json=mail)
    if res.status_code != 200:
        raise fail(res, "Sending the email")
    return res.json()


async def _next(s: Sequence) -> None:
    """The one email of this sequence that is due: sent, or the sequence ends."""
    n, r = len(s.sent), repo()
    gone = await _already_sent(s) if s.sending_at else None
    if not gone:
        if now() - s.due_at > GIVE_UP:
            await r.end(s.id, "failed", f"An email couldn't be sent for a week. {s.note}".strip())
            return
        if n and (why := await _answer(s)):
            await r.end(s.id, *why)
            return
        if not await r.begin(s.id):
            await r.end(s.id, "unsubscribed")  # (nothing changes if it was stopped)
            return
        gone = await _send(s)
    due = None
    if n + 1 < len(s.emails):
        gap = timedelta(days=s.emails[n + 1]["day"] - s.emails[n]["day"])
        due = (s.due_at if now() - s.due_at < LATE else now()) + gap
    await r.record(s, {"id": gone["id"], "thread": gone["threadId"], "at": now().isoformat()}, due)
    log.info("sequence %s: email %d of %d sent", s.id, n + 1, len(s.emails))


async def run_due() -> int:
    """Every email that is due now. How many sequences were looked at."""
    done = 0
    while s := await repo().claim(LEASE):
        done += 1
        try:
            await _next(s)
        except ToolError as e:  # Gmail isn't connected, or didn't take it: shown in the list, and tried again
            log.warning("sequence %s: held: %s", s.id, e)
            await repo().hold(s.id, now() + RETRY, str(e).replace("(Offer connect_account.)", "").strip()[:500])
        except Exception:
            log.exception("sequence %s: failed", s.id)
            await repo().hold(s.id, now() + RETRY, "Something went wrong on Kohda's side. It tries again within the hour.")
    return done


async def _run() -> None:
    while True:
        try:
            await run_due()
        except Exception:  # the database is away for a moment
            log.exception("sequences: couldn't look for emails that are due")
        await asyncio.sleep(EVERY)


def resume() -> None:
    global _loop
    if not public():
        log.info("follow-up emails aren't sent from here: KOHDA_PUBLIC_URL isn't an https address")
        return
    _loop = asyncio.create_task(_run())


async def stop() -> None:
    global _loop
    if _loop:
        _loop.cancel()
        await asyncio.gather(_loop, return_exceptions=True)
    _loop = None
    use(None)


async def member_left(workspace_id: str, user_id: str) -> None:
    if _repo:
        await _repo.member_left(workspace_id, user_id)
