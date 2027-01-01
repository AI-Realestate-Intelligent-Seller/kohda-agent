"""Live cards for coding tasks in Slack: one message per task in a thread, updated while the task moves.

- The card shows Plan › Build › Review › Merge, what the AI is doing, the plan or what changed, the checks and the
  preview, with the buttons for the next step. When the task needs someone (plan ready, ready to review) or ends, the
  card moves to the bottom of the thread, so Slack notifies; other changes update it in place.
- Any owner or admin of the workspace may press the buttons, also in a channel. Others get a line only they see. A task on
  Kohda's own code is for Kohda's developers only (KOHDA_DEVELOPER_EMAILS), whatever their role.
- Cards are kept in cloud.slack_task_cards, so a restart goes on with them. With two Kohda servers on one database,
  only the one holding a card's claim updates it; the other takes over when that one is gone."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from kohda.cloud.models import new_id
from kohda.coding import previews
from kohda.coding import service as desk
from kohda.coding.chat import manager
from kohda.coding.models import OPEN, WORKING, Task
from kohda.coding.plan import questions_in
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.projects import service as projects
from kohda.slack import bot
from kohda.slack.blocks import _esc, answers_in, card_blocks, form, headline, questions_form, typed_in
from kohda.slack.client import Slack
from kohda.slack.store import Card, Thread

log = logging.getLogger("kohda.slack")

OWNER = new_id("srv")  # this server, in the claims
WORKING_EVERY = 10.0  # seconds between looks at a task the AI works on
RESTING_EVERY = 60.0  # … and at one that waits for a person
STALE = 180.0  # a claim not renewed for this long is free
FOLLOW_HOURS = 24.0  # after this long without a new step the card stands still, until someone presses a button
NEWS = ("plan_ready", "ready", "failed", "merged")
MAX_CARDS = 5  # in one answer
DONE = {"build": "Build started by", "approve": "Approved by", "reject": "Rejected by", "cancel": "Cancelled by",
        "changes": "Changes asked by", "replan": "New plan asked by", "answer": "Questions answered by"}
ONLY_MANAGERS = "Only this workspace's owners and admins can decide coding tasks."
ONLY_DEVELOPERS = "Only Kohda's own developers can decide changes to Kohda itself."

_watchers: dict[tuple[str, str], asyncio.Task] = {}
_locks: dict[tuple[str, str], asyncio.Lock] = {}
_shown: dict[tuple[str, str], list[dict]] = {}
_deciding: set[str] = set()  # task ids a button is being carried out for: a second click does nothing


def page_of(workspace_id: str, project_id: str) -> str:
    return f"{settings().web_url.rstrip('/')}/w/{workspace_id}/projects/{project_id}"


def _page(thread: Thread, project: Any) -> str:
    """Where a card's links go. Kohda's own code has no project page: the chat shows its tasks."""
    if projects.is_self(project):
        return f"{settings().web_url.rstrip('/')}/w/{thread.workspace_id}/chat/{thread.kohda_thread_id or ''}"
    return page_of(thread.workspace_id, project.id)


async def _project(thread: Thread, project_id: str) -> Any | None:
    pr = projects.repo()
    return await pr.project(thread.workspace_id, project_id) if pr and project_id else None


def _decides(project: Any, email: str, managing: bool) -> bool:
    return projects.is_developer(email) if projects.is_self(project) else managing


async def after_answer(slack: Slack, thread: Thread, result: dict | None) -> None:
    """The answer started, moved on or looked up coding tasks: their cards go under it."""
    project_id = (result or {}).get("codingProjectId")
    reply = next((m for m in reversed((result or {}).get("messages") or []) if m.get("role") == "assistant"), {})
    numbers = reply.get("codingTasks") or []
    if not project_id or not numbers:
        return
    try:
        thread = await bot.repo().thread_by_id(thread.id) or thread  # with its chat, new since this answer
        project = await _project(thread, project_id)
        found = {t.number: t for t in await desk.repo().list(project_id)} if project else {}
        for number in numbers[-MAX_CARDS:]:
            task = found.get(number)
            if task and (task.status in OPEN or await bot.repo().card(task.id, thread.id)):
                await show(slack, thread, project, task.id, move=True)
                follow(task.id, thread.id)
    except Exception:  # the answer is there already: a card that fails must not turn it into an error
        log.exception("slack: a coding task's card failed")


async def _may_press(thread: Thread, project: Any) -> bool:
    """In a channel someone who decides may come by. In a DM there's only its person."""
    if not thread.channel.startswith("D"):
        return True
    member = await bot.member_by_id(thread.workspace_id, thread.user_id)
    return bool(member) and _decides(project, member.user.email, member.role in ("owner", "admin"))


async def show(slack: Slack, thread: Thread, project: Any, task_id: str, *, move: bool = False, note: str | None = None,
               ts: str = "") -> Task | None:
    """The card as the task is now. `move`: post it again at the bottom of the thread. `note`: who just decided (then
    the person is looking at it, so it stays in place). `ts`: the card's message, if it isn't kept any more."""
    key, store = (task_id, thread.id), bot.repo()
    async with _locks.setdefault(key, asyncio.Lock()):
        task = await desk.repo().get(project.id, task_id)
        if not task:
            return None
        card = await store.card(task_id, thread.id)
        if not card and not move and not ts:
            return task  # its end was shown already
        old = card.ts if card else ts
        bottom = move or not old or (note is None and card is not None and card.status != task.status and task.status in NEWS)
        said = note if note is not None else card.note if card else ""
        extras = await desk.extras(task, project)
        if (extras.get("preview") or {}).get("state") == "ready":
            extras["preview"].update(await previews.link(task.id) or {})
        blocks = card_blocks(thread.id, task, _page(thread, project), extras,
                             said, await _may_press(thread, project))
        text = headline(task)
        if bottom:
            new = await slack.post(thread.channel, thread.thread_ts, text, blocks)
            if new and old:
                await slack.delete(thread.channel, old)
            if not new and not old:
                return task
            old = new or old
        elif blocks != _shown.get(key):
            await slack.update(thread.channel, old, text, blocks)
        now = Card(task_id, thread.id, project.id, old, task.status, said)
        if task.status in OPEN:
            _shown[key] = blocks
            await store.save_card(now, OWNER)
        else:
            _shown.pop(key, None)
            await store.remove_card(now)
        return task


# ---------------------------------------------------------------- following a task


def follow(task_id: str, slack_thread_id: str) -> None:
    key = (task_id, slack_thread_id)
    if key in _watchers and not _watchers[key].done():
        return
    watcher = asyncio.get_running_loop().create_task(_watch(*key))
    _watchers[key] = watcher

    def gone(done: asyncio.Task) -> None:
        if _watchers.get(key) is done:
            _watchers.pop(key, None)

    watcher.add_done_callback(gone)


async def _watch(task_id: str, slack_thread_id: str) -> None:
    pause, failed = WORKING_EVERY, 0
    while failed < 30:
        await asyncio.sleep(pause)
        try:
            pause = await _look(task_id, slack_thread_id)
            failed = 0
        except Exception:  # the database, GitHub or Slack was away: again next round
            failed += 1
            pause = RESTING_EVERY
            log.exception("slack: following a coding task failed")
        if not pause:
            return


async def _look(task_id: str, slack_thread_id: str) -> float:
    """One look at the task. How long until the next one; 0 when there's nothing left to follow."""
    from kohda.cloud.models import now

    store = bot.repo()
    card = await store.card(task_id, slack_thread_id)
    if not card or (card.updated_at and (now() - card.updated_at).total_seconds() > FOLLOW_HOURS * 3600):
        return 0
    if not await store.claim_card(card, OWNER, STALE):
        return RESTING_EVERY  # another Kohda server has it; this one takes over if that one stops
    thread = await store.thread_by_id(slack_thread_id)
    project = await _project(thread, card.project_id) if thread else None
    task = await desk.repo().get(card.project_id, task_id) if project else None
    token = await bot.token_for(thread.team_id) if thread else None
    if not thread or not task or not token:
        await store.remove_card(card)
        return 0
    await desk.sync(task, project)
    task = await show(Slack(token), thread, project, task_id)
    if not task or task.status not in OPEN:
        return 0
    return WORKING_EVERY if task.status in WORKING else RESTING_EVERY


async def resume() -> None:
    """After a restart: go on with the cards of tasks that were moving."""
    try:
        for card in await bot.repo().cards(FOLLOW_HOURS):
            follow(card.task_id, card.slack_thread_id)
    except Exception:  # never keeps Kohda from starting
        log.exception("slack: couldn't go on with the coding cards")


async def stop() -> None:
    """Shutdown: let another server (or this one, restarted) take the cards at once."""
    running = list(_watchers.values())
    for watcher in running:
        watcher.cancel()
    await asyncio.gather(*running, return_exceptions=True)
    _watchers.clear()
    _locks.clear()
    _shown.clear()
    if running:
        try:
            await bot.repo().release_cards(OWNER)
        except Exception:
            log.warning("slack: couldn't release the coding cards", exc_info=True)


# ---------------------------------------------------------------- the card's buttons


def _parsed(value: str) -> dict:
    try:
        found = json.loads(value)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


async def _allowed(slack: Slack, thread: Thread, project: Any, slack_user: str) -> Caller | None:
    """The person who clicked, when they may decide. Otherwise they're told why not."""
    member = await bot.member_for(slack, thread.workspace_id, slack_user)
    caller = bot.caller_for(thread.workspace_id, member, thread.channel) if member else None
    if caller and _decides(project, caller.email, manager(caller)):
        return caller
    why = ONLY_DEVELOPERS if projects.is_self(project) else ONLY_MANAGERS
    await slack.whisper(thread.channel, thread.thread_ts, slack_user, why if caller else bot.NOT_MEMBER)
    return None


async def _where(team_id: str | None, data: dict) -> tuple[Slack, Thread, Any, Task] | None:
    thread = await bot.repo().thread_by_id(str(data.get("t") or ""))
    token = await bot.token_for(team_id)
    if not thread or not token or thread.team_id != team_id:
        return None
    project = await _project(thread, str(data.get("p") or ""))
    task = await desk.repo().get(project.id, str(data.get("k") or "")) if project else None
    return (Slack(token), thread, project, task) if task else None


async def clicked(team_id: str | None, action: str, payload: dict, value: str, slack_user: str) -> None:
    data = _parsed(value)
    found = await _where(team_id, data)
    if not found:
        return
    slack, thread, project, task = found
    caller = await _allowed(slack, thread, project, slack_user)
    if not caller:
        return
    ts = str((payload.get("message") or {}).get("ts") or "")
    if action in ("changes", "replan"):
        hint = "Say it as you'd say it to a colleague."
        view = form("kohda_task", "Ask for changes" if action == "changes" else "Change the plan",
                    f"What should change in #{task.number}?", "Send", {**data, "a": action, "m": ts}, hint)
        if not await slack.open_view(str(payload.get("trigger_id") or ""), view):
            await slack.whisper(thread.channel, thread.thread_ts, slack_user,
                                "Slack didn't open the form. Press the button again, or mention me here with what should change.")
        return
    if action == "answer":
        asked = questions_in(task.plan)
        if task.status == "plan_ready" and asked:
            view = questions_form("kohda_task", f"Questions about #{task.number}", asked, {**data, "a": action, "m": ts}, optional=True)
            if not await slack.open_view(str(payload.get("trigger_id") or ""), view):
                await slack.whisper(thread.channel, thread.thread_ts, slack_user, "Slack didn't open the form. Press the button again.")
        else:
            await slack.whisper(thread.channel, thread.thread_ts, slack_user, "This plan has moved on: its questions are settled.")
        return
    await _decide(found, caller, action, "", ts, slack_user)


async def submitted(team_id: str | None, view: dict, slack_user: str) -> None:
    """The "Ask for changes", "Change the plan" or "Answer its questions" form was sent."""
    data = _parsed(str(view.get("private_metadata") or ""))
    action, text = str(data.get("a") or ""), typed_in(view)
    found = await _where(team_id, data) if action == "answer" or (action in ("changes", "replan") and text) else None
    if not found:
        return
    caller = await _allowed(found[0], found[1], found[2], slack_user)
    if caller and action == "answer":
        asked = questions_in(found[3].plan)
        answers = answers_in(view, len(asked))
        if any(answers):
            await _decide(found, caller, action, "", str(data.get("m") or ""), slack_user, list(zip(asked, answers, strict=True)))
        else:
            await found[0].whisper(found[1].channel, found[1].thread_ts, slack_user,
                                   "No answers were sent. To go on without them, press Build with its assumptions.")
    elif caller:
        await _decide(found, caller, action, text, str(data.get("m") or ""), slack_user)


async def _decide(found: tuple[Slack, Thread, Any, Task], caller: Caller, action: str, text: str, ts: str, slack_user: str,
                  answers: list[tuple[str, str]] | None = None) -> None:
    slack, thread, project, task = found
    if action not in DONE or task.id in _deciding:
        return
    _deciding.add(task.id)
    note: str | None = None
    try:
        if action == "build":
            await desk.build(task, project)
        elif action == "replan":  # what was asked first stays part of the request
            await desk.replan(task, project, text)
        elif action == "answer":
            await desk.replan(task, project, answers=answers)
        elif action == "changes":
            await desk.ask_changes(task, text)
        elif action == "approve":
            await desk.approve(task, project, caller)
        elif action == "reject":
            await desk.reject(task, project, caller)
        else:
            await desk.cancel(task)
        note = f"{DONE[action]} {caller.name}"
    except KohdaError as e:
        await slack.whisper(thread.channel, thread.thread_ts, slack_user, f":warning: {e.message}")
    except Exception:
        log.exception("slack: a coding task's button failed")
        await slack.whisper(thread.channel, thread.thread_ts, slack_user, ":warning: Something went wrong. Try again in a minute.")
    finally:
        _deciding.discard(task.id)
    if note and text:
        note += f": {text[:200]}"
    now = await show(slack, thread, project, task.id, note=note, ts=ts)
    if not now and note and ts:  # the task went with its project (projects/removal.py): no card with old buttons stays
        said = f"The chatbot is out of the code, and {project.name} is deleted from Kohda. {note}"
        await slack.update(thread.channel, ts, said, [{"type": "section", "text": {"type": "mrkdwn", "text": _esc(said)}}])
    if now and now.status in OPEN:
        follow(task.id, thread.id)
