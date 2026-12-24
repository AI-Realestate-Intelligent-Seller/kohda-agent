"""Kohda in Slack: DM the bot or mention it in a channel, and Kohda answers in the thread, as that person, with their
own access in the Kohda workspace the bot was added for (ported from the Hub's slack.flow.ts and slack.chat.ts).

- Who: the Slack account's email must be a member of that Kohda workspace (Slack's users:read.email).
- While Kohda works, its message shows a loader and what it's doing ("Searched your email…"), then becomes the answer.
  The person's message gets 👀, then ✅ or ⚠️.
- A change Kohda proposes gets an approval card (Approve / Reject); only the person who asked can click it.
- A shared channel: others read the answer, so no notes, private knowledge or the person's own apps (chat/service.py).
- Code changes: owners and admins ask in the chat as they would on the web (the Coding desk tools); no separate flow.
Each Slack thread is one Kohda chat; a new DM or mention starts a new one, replies in the thread go on with it."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from kohda.cloud.models import Member
from kohda.cloud.repository import CloudRepo
from kohda.cloud.uploads import MAX_BYTES
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.slack.blocks import answer_blocks, decided_blocks, pending_blocks
from kohda.slack.client import Slack
from kohda.slack.store import SlackRepo, Thread, new_thread

log = logging.getLogger("kohda.slack")

LOADER = ":hourglass_flowing_sand:"
NOT_MEMBER = ("I don't know you yet: your Slack email isn't a member of this Kohda workspace. Ask its owner to invite "
              "that email, accept the invite, then ask me again.")
BUSY = "I'm still on your last message here. Ask again when I've answered."
MAX_FILES = 5

_repo: SlackRepo | None = None
_cloud: CloudRepo | None = None
_locks: dict[str, asyncio.Lock] = {}
_tasks: set[asyncio.Task] = set()
_hand: dict[str, str | None] = {}  # the hand-set token's team id (auth.test), once known
_bots: dict[str, str | None] = {}  # team id → the bot's own Slack user id
background = True  # answer Slack at once and work after (tests turn it off to wait for the work)


def use(repo: SlackRepo | None, cloud: CloudRepo | None) -> None:
    global _repo, _cloud
    _repo, _cloud = repo, cloud
    _hand.clear()
    _bots.clear()


def repo() -> SlackRepo:
    if _repo is None:
        raise KohdaError(503, "slack_off", "Slack isn't running on this Kohda.")
    return _repo


def later(work: Awaitable[Any]) -> None:
    """Runs after Slack got its answer (Slack wants one within 3 seconds and retries otherwise)."""
    task = asyncio.get_running_loop().create_task(work)  # type: ignore[arg-type]
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def run(work: Awaitable[Any]) -> None:
    if background:
        later(work)
    else:
        await work


# ---------------------------------------------------------------- which workspace, which token, which person

async def _hand_team() -> str | None:
    token = settings().slack_bot_token
    if not token:
        return None
    if token not in _hand:
        r = await Slack(token).call("auth.test")
        if not r.get("ok"):
            return None
        _hand[token] = r.get("team_id")
    return _hand[token]


async def token_for(team_id: str | None) -> str | None:
    """The bot token for this Slack workspace: its own ("Add to Slack"), else the one set by hand for that workspace."""
    key = settings().token_key
    if team_id and key and _repo and (found := await _repo.token(team_id, key)):
        return found
    if settings().slack_bot_token and (not team_id or await _hand_team() == team_id):
        return settings().slack_bot_token
    return None


async def workspace_for(team_id: str | None) -> str | None:
    """The Kohda workspace the bot answers for in this Slack workspace."""
    team = await _repo.team(team_id) if team_id and _repo else None
    if team:
        return team.workspace_id
    if settings().slack_bot_workspace and (not team_id or await _hand_team() == team_id):
        return settings().slack_bot_workspace
    return None


async def _bot_user(slack: Slack, team_id: str | None) -> str | None:
    key = team_id or ""
    if key not in _bots:
        team = await _repo.team(team_id) if team_id and _repo else None
        found = team.bot_user_id if team and team.bot_user_id else (await slack.call("auth.test")).get("user_id")
        if not found:
            return None
        _bots[key] = found
    return _bots[key]


async def member_for(slack: Slack, workspace_id: str, slack_user: str) -> Member | None:
    email = await slack.email_of(slack_user)
    if not email or not _cloud:
        return None
    return next((m for m in await _cloud.members(workspace_id) if (m.user.email or "").strip().lower() == email), None)


def caller_for(workspace_id: str, member: Member, channel: str) -> Caller:
    """The member, as the chat engine sees them. Others can read a channel's answer (D… ids are DMs)."""
    return Caller(id=f"{workspace_id}:{member.user.id}", name=member.user.name, email=member.user.email, role=member.role,
                  headers={}, channel="slack_dm" if channel.startswith("D") else "slack_channel")


def _link(url: str) -> str:
    """Kohda's links in a reply: connect links go to Kohda's server, the rest to the web app."""
    s = settings()
    if url.startswith(("/connections/", "/auth/")):
        return s.public_url.rstrip("/") + url
    return s.web_url.rstrip("/") + url if url.startswith("/") else url


def _strip_mentions(text: str) -> str:
    return re.sub(r"<@[A-Z0-9]+>", "", text).strip()


# ---------------------------------------------------------------- events

async def handle_event(service: Any, team_id: str | None, e: dict) -> None:
    """A mention, a DM, or a reply in one of the bot's threads."""
    channel, user, ts = e.get("channel"), e.get("user"), e.get("ts")
    if not channel or not user or not ts or e.get("bot_id") or (e.get("subtype") and e["subtype"] != "file_share"):
        return
    if e.get("type") not in ("app_mention", "message"):
        return
    token, ws = await token_for(team_id), await workspace_for(team_id)
    if not token or not ws:
        log.info("slack: event from %s, which isn't added to a Kohda workspace", team_id)
        return
    slack = Slack(token)
    me = await _bot_user(slack, team_id)
    if user == me:
        return
    dm = e.get("channel_type") == "im"
    root = e.get("thread_ts") or ts
    thread = await repo().thread(channel, root)
    # A channel message counts only as a reply in the bot's own thread; mentions come as app_mention.
    if e["type"] == "message" and not dm and (not thread or not e.get("thread_ts") or (me and f"<@{me}>" in (e.get("text") or ""))):
        return
    if dm and e.get("thread_ts") and not thread:
        return
    member = await member_for(slack, ws, user)
    if not member:
        await slack.post(channel, root, NOT_MEMBER)
        return
    if thread and thread.user_id != member.user.id:
        await slack.post(channel, root, f"This conversation is <@{thread.slack_user}>'s. Mention me in a new message "
                         "to start your own.")
        return
    if not thread:
        thread = await repo().add_thread(new_thread(team_id, channel, root, ws, member.user.id, user))
        if not thread:
            return  # the same message arrived twice
    caller = caller_for(ws, member, channel)
    text = _strip_mentions(e.get("text") or "")
    lock = _locks.setdefault(thread.id, asyncio.Lock())
    if lock.locked():
        await slack.post(channel, root, BUSY)
        return
    async with lock:
        await _chat(service, slack, thread, caller, text, e.get("files") or [], ts)


async def _attachments(slack: Slack, caller: Caller, files: list[dict]) -> list[dict]:
    """Files posted with the message, as Kohda attachments (the person's own uploads in the workspace)."""
    ws, _, user_id = caller.id.partition(":")
    out = []
    for f in files[:MAX_FILES]:
        data = await slack.download(f, MAX_BYTES) if _cloud else None
        if not data:
            continue
        up = await _cloud.add_upload(ws, user_id, "upload", str(f.get("name") or "file")[:200],  # type: ignore[union-attr]
                                     str(f.get("mimetype") or "application/octet-stream"), data)
        out.append({"id": up.id, "name": up.name, "mimeType": up.mime_type, "size": up.size})
    return out


async def _chat(service: Any, slack: Slack, thread: Thread, caller: Caller, text: str, files: list[dict],
                msg_ts: str | None = None) -> None:
    attachments = await _attachments(slack, caller, files)
    question = text or ("Here's a file." if attachments else "")
    if not question:
        await slack.post(thread.channel, thread.thread_ts, "Ask me something, or tell me what to do.")
        return

    async def ask(emit: Callable[[dict], None]) -> dict:
        return await service.ask(caller, question[:4000], thread.kohda_thread_id, attachments or None, emit)

    await _turn(slack, thread, caller, ask, msg_ts)


class _Progress:
    """Updates the bot's "working" message as Kohda goes, at most every 2 seconds (Slack's rate limits)."""

    def __init__(self, slack: Slack, channel: str, ts: str | None):
        self.slack, self.channel, self.ts = slack, channel, ts
        self.label = self.shown = "Thinking…"
        self.last = 0.0
        self.task: asyncio.Task | None = None
        self.stopped = False

    def emit(self, e: dict) -> None:
        if e.get("type") == "steps" and e.get("steps"):
            self.label = re.sub(r"^[✓✗]\s*", "", str(e["steps"][-1]))
        elif e.get("type") == "text":
            self.label = "Writing the answer…"
        else:
            return
        if self.ts and not self.task and not self.stopped:
            self.task = asyncio.get_running_loop().create_task(self._flush())

    async def _flush(self) -> None:
        await asyncio.sleep(max(0.0, 2.0 - (time.monotonic() - self.last)))
        self.task = None
        if self.stopped or self.label == self.shown or not self.ts:
            return
        self.shown, self.last = self.label, time.monotonic()
        await self.slack.update(self.channel, self.ts, f"{LOADER} {self.label}")

    def stop(self) -> None:
        self.stopped = True
        if self.task:
            self.task.cancel()


async def _mark(slack: Slack, channel: str, ts: str | None, old: str | None, new: str) -> None:
    if ts:
        if old:
            await slack.react(channel, ts, old, remove=True)
        await slack.react(channel, ts, new)


async def _turn(slack: Slack, thread: Thread, caller: Caller, run_: Callable[[Callable[[dict], None]], Awaitable[dict]],
                msg_ts: str | None = None) -> None:
    """One turn with Kohda: the loader message becomes the answer; changes to approve get their own card."""
    channel, root = thread.channel, thread.thread_ts
    await _mark(slack, channel, msg_ts, None, "eyes")
    status = await slack.post(channel, root, f"{LOADER} Thinking…")
    live = _Progress(slack, channel, status)
    try:
        result = await run_(live.emit)
    except Exception as e:  # whatever went wrong, the person sees a line, never silence
        live.stop()
        why = e.message if isinstance(e, KohdaError) else "something went wrong. Please try again."
        if not isinstance(e, KohdaError):
            log.exception("slack: answer failed")
        note = f":warning: I couldn't answer: {why}"
        if not (status and await slack.update(channel, status, note)):
            await slack.post(channel, root, note)
        await _mark(slack, channel, msg_ts, "eyes", "warning")
        if isinstance(e, KohdaError) and e.status == 404 and thread.kohda_thread_id:
            await repo().set_chat(thread.id, None)  # the chat was deleted in Kohda: the next message starts a new one
        return
    live.stop()
    reply = next((m for m in reversed(result.get("messages") or []) if m.get("role") == "assistant"), {"text": ""})
    text = (reply.get("text") or "Done.")[:300]
    shown = False
    for rich in (True, False):  # rich blocks first; if Slack refuses them (a table it doesn't like), plain text
        blocks = answer_blocks(thread.id, reply, _link, rich)
        shown = await slack.update(channel, status, text, blocks) if status else bool(await slack.post(channel, root, text, blocks))
        if shown:
            break
    await _files(slack, thread, caller, (reply.get("images") or []) + (reply.get("files") or []))
    pending = [p for p in result.get("pending") or [] if "browser" not in p]
    if pending:
        await slack.post(channel, root, "Waiting for your OK", pending_blocks(thread.id, pending))
    if result.get("id") and result["id"] != thread.kohda_thread_id:
        await repo().set_chat(thread.id, result["id"])
    await _mark(slack, channel, msg_ts, "eyes", "white_check_mark")


async def _files(slack: Slack, thread: Thread, caller: Caller, made: list[dict]) -> None:
    """Images, audio and files Kohda made, uploaded into the thread (a link to the web app if Slack won't take them)."""
    ws, _, user_id = caller.id.partition(":")
    missed = 0
    for f in made[:5]:
        found = await _cloud.upload_data(f["id"], ws, user_id) if f.get("id") and _cloud else None
        if not found or not await slack.upload(thread.channel, thread.thread_ts, f.get("name") or found[0].name, found[1]):
            missed += 1
    if missed:
        await slack.post(thread.channel, thread.thread_ts, f"I made {missed} file{'s' if missed > 1 else ''} I couldn't "
                         f"post here: <{_link(f'/w/{ws}/chat/{thread.kohda_thread_id or ''}')}|open the chat in Kohda>.")


# ---------------------------------------------------------------- buttons

def _when() -> str:
    t = int(time.time())
    return f"<!date^{t}^{{time}}|{datetime.fromtimestamp(t, UTC).strftime('%H:%M')} UTC>"


async def handle_action(service: Any, team_id: str | None, payload: dict) -> None:
    """Approve / Reject on a change Kohda proposed, or one of its reply buttons."""
    if payload.get("type") != "block_actions":
        return
    action = (payload.get("actions") or [{}])[0]
    aid, value, clicker = str(action.get("action_id") or ""), str(action.get("value") or ""), (payload.get("user") or {}).get("id")
    if not aid.startswith("kohda_") or aid.startswith("kohda_open_") or not value or not clicker:
        return
    said = ""
    if aid.startswith("kohda_reply_"):
        try:
            parsed = json.loads(value)
            value, said = str(parsed.get("t") or ""), str(parsed.get("v") or "")
        except (ValueError, AttributeError):
            return
    thread = await repo().thread_by_id(value)
    token = await token_for(team_id)
    if not thread or not token or thread.team_id != team_id:
        return
    slack = Slack(token)
    if clicker != thread.slack_user:
        await slack.post(thread.channel, thread.thread_ts, f"Only <@{thread.slack_user}> can answer this.")
        return
    member = await member_for(slack, thread.workspace_id, clicker)
    if not member or member.user.id != thread.user_id:
        await slack.post(thread.channel, thread.thread_ts, NOT_MEMBER)
        return
    caller = caller_for(thread.workspace_id, member, thread.channel)
    message = payload.get("message") or {}
    where = (payload.get("channel") or {}).get("id") or thread.channel

    async def close(outcome: str) -> None:
        if message.get("ts"):
            await slack.update(where, message["ts"], re.sub(r"<[^>]+>", "", outcome).strip(), decided_blocks(message.get("blocks"), outcome))

    lock = _locks.setdefault(thread.id, asyncio.Lock())
    if lock.locked():
        await slack.post(thread.channel, thread.thread_ts, BUSY)
        return
    async with lock:
        kohda = thread.kohda_thread_id
        if aid == "kohda_confirm" and kohda:
            await close(f":white_check_mark: Approved by *{member.user.name}* · {_when()}")

            async def confirm(emit: Callable[[dict], None]) -> dict:
                return await service.confirm(caller, kohda, emit)

            await _turn(slack, thread, caller, confirm)
        elif aid == "kohda_cancel" and kohda:
            try:
                await service.cancel(caller, kohda)
                await close(f":x: Rejected by *{member.user.name}* · {_when()}. Nothing was changed.")
            except KohdaError as e:
                await slack.post(thread.channel, thread.thread_ts, f":warning: Couldn't reject: {e.message}")
        elif aid.startswith("kohda_reply_") and said:
            await slack.post(thread.channel, thread.thread_ts, f"_{member.user.name}: {said[:300]}_")
            await _chat(service, slack, thread, caller, said, [])
