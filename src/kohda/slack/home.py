"""Kohda's Home tab in Slack, the "Ask Kohda" form, and the /kohda command.

/kohda and the form work from anywhere in Slack, so the answer goes to the person's DM with Kohda: nobody in the
channel where they typed it sees the question or the answer."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from kohda.agent_folder.skills import agent
from kohda.cloud.models import Member
from kohda.coding import service as desk
from kohda.coding.models import OPEN, Task
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.panel import remote
from kohda.projects import service as projects
from kohda.slack import bot
from kohda.slack.blocks import STATUS, _clean, _esc, button, form, typed_in
from kohda.slack.cards import page_of
from kohda.slack.client import Slack, respond

log = logging.getLogger("kohda.slack")
MAX_TASKS = 15
MAX_PROJECTS = 15
ASK = "kohda_ask"
ASKED = "I'm on it. The answer comes in your direct messages with me."


def ask_form() -> dict:
    return form(ASK, f"Ask {agent().name}", "What do you want to know or do?", "Ask", {},
                "The answer comes in your direct messages.")


def _section(text: str, accessory: dict | None = None) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}, **({"accessory": accessory} if accessory else {})}


async def _work(workspace_id: str) -> tuple[list, list[tuple[Any, Task]]]:
    """The workspace's projects, and their coding tasks that aren't finished (newest first)."""
    pr = projects.repo()
    found = [p for p in await pr.projects(workspace_id) if not projects.is_self(p)] if pr else []
    tasks: list[tuple[Any, Task]] = []
    for p in found:
        try:
            tasks += [(p, t) for t in await desk.repo().list(p.id) if t.status in OPEN]
        except KohdaError:
            break  # no Coding desk on this Kohda

    async def fresh(p: Any, t: Task) -> tuple[Any, Task]:
        try:
            return p, await desk.sync(t, p)
        except Exception:
            return p, t  # as it was last seen

    tasks.sort(key=lambda x: x[1].created_at, reverse=True)
    return found, [x for x in await asyncio.gather(*(fresh(p, t) for p, t in tasks[:MAX_TASKS])) if x[1].status in OPEN]


def _task_blocks(workspace_id: str, tasks: list[tuple[Any, Task]]) -> list[dict]:
    return [_section(f"*#{t.number} {_clean(_esc(t.title))}*\n{_esc(p.name)}  ·  {STATUS.get(t.status, t.status)}",
                     button(f"kohda_open_task_{i}", "Open", url=page_of(workspace_id, p.id))) for i, (p, t) in enumerate(tasks)]


async def _who(team_id: str | None, slack_user: str) -> tuple[Slack, str, Member | None, str] | None:
    """The bot, its Kohda workspace, the person, and what to tell them when Kohda can't answer them."""
    token, ws = await bot.token_for(team_id), await bot.workspace_for(team_id)
    if not token or not ws:
        return None
    slack = Slack(token)
    return slack, ws, *await bot.person_for(slack, team_id, ws, slack_user)


async def publish(team_id: str | None, slack_user: str) -> None:
    """The Home tab, made fresh each time someone opens it."""
    found = await _who(team_id, slack_user)
    if not found:
        return
    slack, ws, member, sorry = found
    if not member:
        await slack.publish_home(slack_user, [_section(sorry)])
        return
    if member.user.panel_project:  # an app's user: nothing of Kohda's own
        await slack.publish_home(slack_user, [
            {"type": "header", "text": {"type": "plain_text", "text": f"Hi {member.user.name.split(' ')[0] or 'there'}"[:150]}},
            _section(f"Ask {agent().name} anything here, in a direct message, by mentioning it in a channel, or with `/kohda`. It works as you, "
                     "with your own access, and asks before it changes anything."),
            {"type": "actions", "elements": [button("kohda_home_ask", f"Ask {agent().name}", "ask", style="primary"),
                                             button("kohda_open_app", "Open the app", url=await remote.address(member.user.panel_project))]}])
        return
    known, tasks = await _work(ws)
    web = f"{settings().web_url.rstrip('/')}/w/{ws}"
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"Hi {member.user.name.split(' ')[0] or 'there'}"[:150]}},
        _section(f"Ask {agent().name} anything here, in a direct message, by mentioning it in a channel, or with `/kohda`. It answers "
                 "as you, with your own access, and asks before it changes anything."),
        {"type": "actions", "elements": [button("kohda_home_ask", f"Ask {agent().name}", "ask", style="primary"),
                                         button("kohda_open_web", "Open Kohda", url=web)]},
        {"type": "divider"}, _section("*Coding tasks*")]
    blocks += _task_blocks(ws, tasks) or [_section("Nothing is being built right now.")]
    ready = [p for p in known if p.approved_profile_id]
    if ready:
        blocks += [{"type": "divider"}, _section("*Projects*")]
        blocks += [_section(_esc(p.name), button(f"kohda_open_project_{i}", "Open", url=page_of(ws, p.id)))
                   for i, p in enumerate(ready[:MAX_PROJECTS])]
    await slack.publish_home(slack_user, blocks)


async def open_ask(team_id: str | None, trigger_id: str) -> bool:
    token = await bot.token_for(team_id)
    return bool(token) and await Slack(token).open_view(trigger_id, ask_form())


async def _ask(service: Any, team_id: str | None, slack_user: str, text: str) -> str:
    """Asks in the person's DM. What to tell them where they typed it."""
    found = await _who(team_id, slack_user)
    if not found:
        return "Kohda isn't added to this Slack workspace."
    slack, ws, member, sorry = found
    if not member:
        return sorry
    dm = await slack.open_dm(slack_user)
    root = await slack.post(dm, None, f"*You asked:* {_esc(text)}") if dm else None
    if not dm or not root:
        return "I couldn't open a direct message with you. Message me directly instead."
    bot.later(bot.start(service, slack, team_id, ws, member, slack_user, dm, root, text)) if bot.background else await bot.start(
        service, slack, team_id, ws, member, slack_user, dm, root, text)
    return ASKED


async def submitted(service: Any, team_id: str | None, view: dict, slack_user: str) -> None:
    text = typed_in(view)
    if text:
        said = await _ask(service, team_id, slack_user, text)
        if said != ASKED and (token := await bot.token_for(team_id)):
            slack = Slack(token)
            if dm := await slack.open_dm(slack_user):
                await slack.post(dm, None, said)


async def command(service: Any, form_: dict[str, str]) -> None:
    """/kohda <question> · /kohda (a form) · /kohda tasks · /kohda help"""
    team_id, user, url = form_.get("team_id"), form_.get("user_id") or "", form_.get("response_url") or ""
    text = (form_.get("text") or "").strip()
    name = form_.get("command") or "/kohda"
    app = await bot.app_of(team_id)  # an app's users have no coding tasks of Kohda's
    help_ = (f"`{name} <your question>`  ask me; the answer comes in your direct messages\n"
             + ("" if app else f"`{name} tasks`  coding tasks that aren't finished\n") + f"`{name}`  a form to write a longer question")
    try:
        if not text:
            if not await open_ask(team_id, form_.get("trigger_id") or ""):
                await respond(url, help_)
        elif text.lower() == "help":
            await respond(url, help_)
        elif text.lower() == "tasks" and not app:
            found = await _who(team_id, user)
            if not found or not found[2]:
                await respond(url, found[3] if found else "Kohda isn't added to this Slack workspace.")
                return
            _, tasks = await _work(found[1])
            await respond(url, f"{len(tasks)} coding task{'' if len(tasks) == 1 else 's'} not finished" if tasks else
                          "Nothing is being built right now.", _task_blocks(found[1], tasks) or None)
        else:
            await respond(url, await _ask(service, team_id, user, text))
    except Exception:
        log.exception("slack: a command failed")
        await respond(url, ":warning: Something went wrong. Please try again.")
