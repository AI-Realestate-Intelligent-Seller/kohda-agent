"""'Add to Slack': a Kohda workspace owner or admin adds the bot to a Slack workspace (Slack's OAuth v2), no tokens to
copy (ported from the Hub's slack.workspaces.ts).

  1. GET /slack/install/start?workspace=…  → Slack's "Allow" page, with the bot's permissions and a signed state
     (this person, this Kohda workspace, 10 minutes), so the callback can't be forged. No cookie is needed when it
     comes back: the callback may be on another address (ngrok) than the page that started it.
  2. Slack sends the browser back to /auth/slack/callback (the same redirect URL as a person's Slack connection);
     Kohda trades the code for the workspace's bot token and keeps it encrypted, tied to that Kohda workspace.
  3. Everyone in that Slack whose email is a member of the Kohda workspace gets a welcome DM.
Removing it (Settings, or uninstalling the app in Slack) deletes the token."""

from __future__ import annotations

import logging
import secrets
from urllib.parse import urlencode

import httpx

from kohda.cloud.connections import SLACK_BOT_SCOPES, slack_ready, slack_redirect
from kohda.cloud.repository import CloudRepo
from kohda.cloud.tokens import safe_next, sign_state
from kohda.connectors.http import http
from kohda.core.config import settings
from kohda.panel import access, remote
from kohda.projects import service as projects
from kohda.projects.models import Project
from kohda.slack import bot
from kohda.slack.client import Slack
from kohda.slack.store import Team

log = logging.getLogger("kohda.slack")

# What the bot needs: mentions and DMs to it, joining new channels, reading the thread it is mentioned in, posting, people's emails (to match Kohda
# members), files posted to it, and its 👀/✅ reactions (cloud/connections.py, shared with Connect Slack).
BOT_SCOPES = SLACK_BOT_SCOPES
MAX_WELCOMES = 150


def ready() -> bool:
    return slack_ready() and bool(settings().slack_signing_secret and settings().token_key)


def start(workspace_id: str, user_id: str, project_id: str = "", back: str = "") -> str:
    """Slack's Allow page for this person and Kohda workspace. No cookie: Slack may send the browser back to another
    address (ngrok, the API's domain) than the one it left from, so the signed 10-minute state alone says who it is
    (as the Hub does), and that person must still be an owner or admin when it comes back. For an app
    (`project_id`), its server asked for it with the app's secret, and the browser goes back to its page `back`."""
    state = sign_state({"p": "slack", "t": "slack_install", "n": secrets.token_urlsafe(16), "w": workspace_id, "u": user_id,
                        **({"a": project_id, "b": back} if project_id else {}),
                        "r": slack_redirect()})
    url = "https://slack.com/oauth/v2/authorize?" + urlencode({
        "client_id": settings().slack_client_id, "scope": ",".join(BOT_SCOPES), "redirect_uri": slack_redirect(),
        "state": state})
    return url


async def _app(data: dict) -> Project | None:
    """The app this was started for, while it's still connected."""
    pr = projects.repo()
    found = await pr.project(str(data.get("w") or ""), str(data.get("a"))) if pr and data.get("a") else None
    return found if found and found.kind == "app" else None


def _settings_page(workspace_id: str, **result: str) -> str:
    return f"{settings().web_url.rstrip('/')}{safe_next(f'/w/{workspace_id}/settings')}?{urlencode(result)}#slack"


async def finish(data: dict, code: str, error: str, r: CloudRepo) -> str:
    """The callback: where the browser goes next (the workspace's Settings, or the app's own page, with ?slack=<result>)."""
    ws = str(data.get("w") or "")
    app = await _app(data)

    def page(**result: str) -> str:
        return f"{app.app_url}{safe_next(str(data.get('b') or '/'))}?{urlencode(result)}#slack" if app else _settings_page(ws, **result)

    if error:
        return page(slack="cancelled" if error == "access_denied" else "error")
    if data.get("p") != "slack" or not code or not ready() or (data.get("a") and not app):
        return page(slack="expired")
    # The person must still be an owner or admin of that workspace. An app has its own admins: its server checked them.
    member = next((m for m in await r.members(ws) if m.user.id == data.get("u")), None) if ws and not app else None
    if not app and (not member or member.role not in ("owner", "admin")):
        return page(slack="expired")
    by = member.user.id if member else str(data.get("u") or "") or None
    s = settings()
    redirect = str(data.get("r") or "") or slack_redirect()  # the one the start gave Slack: it wants the very same here
    try:
        res = await http().post("https://slack.com/api/oauth.v2.access", timeout=15.0, data={
            "client_id": s.slack_client_id, "client_secret": s.slack_client_secret, "code": code,
            "redirect_uri": redirect})
        got = res.json() if res.status_code == 200 else {}
    except httpx.HTTPError as e:
        log.warning("slack install: exchange unreachable: %s", e.__class__.__name__)
        return page(slack="error")
    team_id = (got.get("team") or {}).get("id")
    if not got.get("ok") or not got.get("access_token") or got.get("token_type") != "bot" or not team_id:
        log.warning("slack install: exchange refused: %s (redirect_uri %r)", got.get("error"), redirect)
        return page(slack="error")
    team = Team(team_id=team_id, workspace_id=ws, team_name=str((got.get("team") or {}).get("name") or team_id)[:200],
                bot_user_id=got.get("bot_user_id"), scopes=str(got.get("scope") or ""), installed_by=by, project_id=app.id if app else None)
    await bot.repo().save_team(team, got["access_token"], s.token_key)
    log.info("slack install: %s added to workspace %s by %s", team_id, ws, by)
    try:
        sent = await welcome(team_id, r)
    except Exception:  # the bot is added either way; the welcome can be sent again from Settings
        log.exception("slack install: welcome DMs failed")
        sent = 0
    return page(slack="connected", team=team.team_name, welcomed=str(sent))


async def adopt(found: dict | None, workspace_id: str, user_id: str, r: CloudRepo) -> str:
    """The bot that came with a person's Connect Slack. The first person from a Slack workspace adds it for their Kohda
    workspace; later ones refresh its token. A Slack already tied to another Kohda workspace stays there (only an
    owner or admin moves it, with Add to Slack), unless nobody is a member there any more: then the bot could answer
    no one, so an owner or admin connecting takes it over. Returns added · updated · elsewhere · none."""
    key = settings().token_key
    if not found or not key:
        return "none"
    store = bot.repo()
    existing = await store.team(found["team_id"])
    person = await r.user(user_id)
    if not existing and person and person.panel_project:
        return "none"  # an app's user connecting their own Slack: only the app's admins add the bot
    if existing and existing.workspace_id != workspace_id:
        role = next((m.role for m in await r.members(workspace_id) if m.user.id == user_id), None)
        if role not in ("owner", "admin") or await r.members(existing.workspace_id):
            return "elsewhere"
        existing = None  # nobody left there: added here as new
    await store.save_team(Team(team_id=found["team_id"], workspace_id=workspace_id, team_name=str(found["team_name"])[:200],
                               bot_user_id=found.get("bot_user_id"), scopes=found.get("scopes", ""),
                               installed_by=existing.installed_by if existing else user_id,
                               project_id=existing.project_id if existing else None), found["token"], key)
    if existing:
        return "updated"
    log.info("slack: bot added to workspace %s with %s's Connect Slack", workspace_id, user_id)
    try:
        await welcome(found["team_id"], r)
    except Exception:  # the bot is added either way; the welcome can be sent again from Settings
        log.exception("slack: welcome DMs failed")
    return "added"


def welcome_text(role: str, name: str, kohda: str) -> str:
    first = name.split(" ")[0] or name
    if role in ("owner", "admin"):
        return (f"Hi {first}, I'm {kohda}, now in this Slack. DM me, or mention me in a channel, with anything you'd "
                "ask me in the web app: questions, summaries, your projects, a change to one of your apps. I answer as "
                "you, with your own access, and I ask before changing anything. I join new public channels by myself; add me to an older or private one with `/invite`.")
    return (f"Hi {first}, I'm {kohda}, now in this Slack. DM me or mention me with questions, e.g. \"what's on my plate "
            "today?\". I answer as you, with your own access, and I ask before changing anything.")


def app_welcome(name: str, kohda: str) -> str:
    return (f"Hi {name.split(' ')[0] or name}, I'm {kohda}, now in this Slack. DM me, or mention me in a channel, with anything you'd ask me "
            "in the app: questions, summaries, or something to do for you. I work as you, with your own access, and I ask before changing anything.")


async def welcome(team_id: str, r: CloudRepo) -> int:
    """A welcome DM to each person in the Slack whose email is a member of the Kohda workspace."""
    from kohda.agent_folder.skills import agent

    team = await bot.repo().team(team_id)
    token = await bot.token_for(team_id)
    if not team or not token:
        return 0
    slack = Slack(token)
    by_email = {(m.get("profile") or {}).get("email", "").lower(): m["id"] for m in await slack.members()
                if not m.get("deleted") and not m.get("is_bot") and (m.get("profile") or {}).get("email")}
    if team.project_id:
        found = await access.among(team.workspace_id, await remote.people(team.project_id, list(by_email)), r)
        greet = [(u.email, app_welcome(u.name, agent().name)) for u in found]
    else:
        greet = [(m.user.email or "", welcome_text(m.role, m.user.name, agent().name)) for m in await r.members(team.workspace_id)]
    sent = 0
    for email, text in greet[:MAX_WELCOMES]:
        slack_user = by_email.get(email.lower())
        dm = await slack.open_dm(slack_user) if slack_user else None
        if dm and await slack.post(dm, None, text):
            sent += 1
    await bot.repo().set_welcomed(team_id, sent)
    return sent


async def remove(team_id: str, *, revoke: bool) -> bool:
    """Removed in Settings (revoke the token at Slack too) or uninstalled in Slack: the token is deleted."""
    if revoke and (token := await bot.token_for(team_id)):
        await Slack(token).call("auth.revoke")
    removed = await bot.repo().remove_team(team_id)
    if removed:
        log.info("slack: workspace %s removed (revoked: %s)", team_id, revoke)
    return removed
