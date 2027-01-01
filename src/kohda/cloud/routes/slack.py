"""Slack (Phase 6).

Slack calls these (each request signed with the Slack app's Signing Secret over the exact bytes it sent):
  POST /slack/events    Event Subscriptions: the URL check ("challenge"), mentions, DMs, new channels, the Home tab, uninstalls
  POST /slack/actions   Interactivity: button clicks (Approve / Reject, reply buttons, coding cards) and forms sent
  POST /slack/commands  the /kohda command
Kohda answers at once and does the work after (Slack retries when an answer takes over 3 s; retries are ignored, so
nothing runs twice).

Workspace owners and admins (Settings › Slack):
  GET    /slack/install/start?workspace=…            "Add to Slack": a browser redirect to Slack's Allow page
  GET    /workspaces/{id}/slack                      what's added (never the tokens) and the URLs for the Slack app
  POST   /workspaces/{id}/slack/{team}/welcome       send the welcome DMs again
  DELETE /workspaces/{id}/slack/{team}               remove the bot (revokes its token at Slack)"""

from __future__ import annotations

import json
import logging
import re
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from kohda.api.tracing import TracedRoute
from kohda.cloud.connections import slack_redirect
from kohda.cloud.security import Me, Repo, member_of
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.slack import bot, home, install
from kohda.slack.client import valid_signature, why_refused

log = logging.getLogger("kohda.slack")
router = APIRouter(tags=["Slack"], route_class=TracedRoute)
TEAM = re.compile(r"^[TE][A-Z0-9]{4,20}$")


async def _signed(request: Request) -> bytes:
    raw = await request.body()
    secret = settings().slack_signing_secret
    if not secret:
        raise KohdaError(503, "slack_off", "Slack isn't set up on this Kohda (KOHDA_SLACK_SIGNING_SECRET is missing).")
    ts, sig = request.headers.get("x-slack-request-timestamp"), request.headers.get("x-slack-signature")
    if not valid_signature(secret, raw, ts, sig):
        log.warning("slack: request refused: %s", why_refused(secret, ts, sig))
        raise KohdaError(401, "bad_signature", "Bad Slack signature.")
    return raw


@router.post("/slack/events", summary="Slack's Event Subscriptions (signed by Slack)", include_in_schema=False)
async def events(request: Request):
    raw = await _signed(request)
    try:
        body = json.loads(raw)
    except ValueError as e:
        raise KohdaError(400, "bad_request", "Not JSON.") from e
    if body.get("type") == "url_verification":  # saving the Request URL in the Slack app
        return {"challenge": body.get("challenge")}
    if request.headers.get("x-slack-retry-num"):  # Slack retries when an answer was slow: the first try has it
        return Response(status_code=200)
    event, team = body.get("event") or {}, body.get("team_id")
    if body.get("type") == "event_callback" and team and event.get("type") in ("app_uninstalled", "tokens_revoked"):
        await install.remove(team, revoke=False)
        return Response(status_code=200)
    if body.get("type") == "event_callback" and event.get("type") == "app_home_opened":
        if event.get("tab", "home") == "home" and event.get("user"):
            await bot.run(home.publish(team, event["user"]))
        return Response(status_code=200)
    if body.get("type") == "event_callback" and event.get("type") == "channel_created":
        await bot.run(bot.join_new(team, event.get("channel")))
        return Response(status_code=200)
    if body.get("type") == "event_callback" and event:
        await bot.run(bot.handle_event(request.app.state.service, team, event))
    return Response(status_code=200)


@router.post("/slack/actions", summary="Slack's Interactivity: button clicks (signed by Slack)", include_in_schema=False)
async def actions(request: Request):
    raw = await _signed(request)
    try:
        payload = json.loads(parse_qs(raw.decode())["payload"][0])
    except (KeyError, IndexError, ValueError):
        return Response(status_code=200)
    if not request.headers.get("x-slack-retry-num"):
        await bot.run(bot.handle_action(request.app.state.service, (payload.get("team") or {}).get("id"), payload))
    return Response(status_code=200)


@router.post("/slack/commands", summary="Slack's /kohda command (signed by Slack)", include_in_schema=False)
async def commands(request: Request):
    raw = await _signed(request)
    found = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
    await bot.run(home.command(request.app.state.service, found))
    return Response(status_code=200)


async def _manager(workspace_id: str, me, r):
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owners and admins can add Slack.")
    return ws


@router.get("/slack/install/start", summary="Add to Slack: a browser redirect to Slack's Allow page")
async def install_start(workspace: str, me: Me, r: Repo):
    ws = await _manager(workspace, me, r)
    if not install.ready():
        raise KohdaError(501, "not_configured", "Slack isn't set up on this Kohda: set KOHDA_SLACK_CLIENT_ID, "
                         "KOHDA_SLACK_CLIENT_SECRET, KOHDA_SLACK_SIGNING_SECRET and KOHDA_TOKEN_KEY.")
    return RedirectResponse(install.start(ws.id, me.id), status_code=302)


@router.get("/workspaces/{workspace_id}/slack", summary="The Slack workspaces the bot was added to, and its setup URLs")
async def listed(workspace_id: str, me: Me, r: Repo):
    ws = await _manager(workspace_id, me, r)
    base = settings().public_url.rstrip("/")
    teams = await bot.repo().teams(ws.id)
    names = {m.user.id: m.user.name for m in await r.members(ws.id)}
    return {
        "canConnect": install.ready(),
        "redirectUri": slack_redirect(),
        "eventsUrl": f"{base}/slack/events",
        "actionsUrl": f"{base}/slack/actions",
        "commandsUrl": f"{base}/slack/commands",
        "workspaces": [{"teamId": t.team_id, "teamName": t.team_name, "installedBy": names.get(t.installed_by or ""),
                        "welcomed": t.welcomed, "createdAt": t.created_at.isoformat() if t.created_at else None,
                        "byHand": False} for t in teams]
        + ([{"teamId": None, "teamName": "Set by hand (KOHDA_SLACK_BOT_TOKEN)", "installedBy": None, "welcomed": None,
             "createdAt": None, "byHand": True}] if settings().slack_bot_token and settings().slack_bot_workspace == ws.id else []),
    }


async def _team(workspace_id: str, team: str, me, r):
    ws = await _manager(workspace_id, me, r)
    found = await bot.repo().team(team) if TEAM.match(team) else None
    if not found or found.workspace_id != ws.id:
        raise KohdaError(404, "not_found", "That Slack workspace isn't added here.")
    return found


@router.post("/workspaces/{workspace_id}/slack/{team}/welcome", summary="Send the welcome DMs again")
async def welcome_again(workspace_id: str, team: str, me: Me, r: Repo):
    found = await _team(workspace_id, team, me, r)
    return {"sent": await install.welcome(found.team_id, r)}


@router.delete("/workspaces/{workspace_id}/slack/{team}", status_code=204, summary="Remove the bot from a Slack workspace")
async def remove(workspace_id: str, team: str, me: Me, r: Repo):
    found = await _team(workspace_id, team, me, r)
    await install.remove(found.team_id, revoke=True)
