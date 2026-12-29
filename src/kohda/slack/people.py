"""An app's person connects their own Slack, only in a Slack workspace the app's admins added the bot to.

They only give their own access (user scopes), never the bot. Kohda then reads, searches and posts as them (each post after
Confirm), and the bot knows them by their Slack account, also when their Slack email isn't the one they have in the app.
It starts from the app's own settings page (cloud/routes/apps.py) or from Connect in the chat (cloud/routes/connections.py)
and comes back through /auth/slack/callback."""

from __future__ import annotations

import logging
import secrets

from kohda.cloud import connections
from kohda.cloud.models import User
from kohda.cloud.repository import CloudRepo
from kohda.cloud.tokens import safe_next, sign_state
from kohda.core.config import settings
from kohda.projects.models import Project
from kohda.slack import bot
from kohda.slack.client import Slack
from kohda.slack.store import Team

log = logging.getLogger("kohda.slack")
NO_TEAM = "Slack isn't connected here yet. An admin has to add it first."


async def teams_of(project: Project) -> list[Team]:
    return [t for t in await bot.repo().teams(project.workspace_id) if t.project_id == project.id]


async def start(project: Project, user: User, back: str, *, in_app: bool) -> str:
    """Slack's Allow page, on the app's own Slack workspace. `in_app`: `back` is the app's page, not one of Kohda's."""
    teams = await teams_of(project)
    if not teams:
        raise connections.ConnectError(NO_TEAM)
    redirect = connections.slack_redirect()
    state = sign_state({"p": "slack", "app": "slack", "n": secrets.token_urlsafe(16), "next": safe_next(back), "connect": project.workspace_id,
                        "u": user.id, "pt": 1, "r": redirect, **({"a": project.id} if in_app else {})})
    return connections.slack_person_url(state, redirect, teams[0].team_id if len(teams) == 1 else "")


async def finish(project: Project, user: User, code: str, redirect: str, r: CloudRepo) -> None:
    """Back from Slack: keep the connection, unless it's for another Slack workspace. Raises ConnectError."""
    account, scopes, tokens, team_id, slack_user = await connections.slack_person(code, redirect)
    teams = await teams_of(project)
    if not team_id or not slack_user or team_id not in {t.team_id for t in teams}:
        await Slack(tokens.access).call("auth.revoke")
        names = " or ".join(t.team_name or t.team_id for t in teams)
        raise connections.WrongTeam(f"That's another Slack workspace. Choose {names} on Slack's page." if names else NO_TEAM)
    await r.save_connection(project.workspace_id, user.id, "slack", account, scopes, tokens, settings().token_key)
    await bot.repo().link_person(team_id, slack_user, user.id, user.email or "")
    log.info("slack: %s connected their own account in %s", user.id, team_id)


async def disconnect(project: Project, user: User, r: CloudRepo) -> bool:
    key = settings().token_key
    tokens = await r.connection_tokens(project.workspace_id, user.id, "slack", key) if key else None
    await bot.repo().unlink_person(user.id)
    if not await r.delete_connection(project.workspace_id, user.id, "slack"):
        return False
    if tokens:  # only their own token: the bot stays. Best effort.
        await Slack(tokens.access).call("auth.revoke")
    log.info("slack: %s disconnected their own account", user.id)
    return True
