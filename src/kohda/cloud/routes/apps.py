"""Connecting an app that describes itself (no repository): SpaceMatch's Hub and the like.

  1. The app's server makes a secret verifier and sends its admin to Kohda's web app with the verifier's sha256.
  2. POST /workspaces/{id}/apps/connect   an owner or admin approves → the address to go back to, with a one-time code
  3. POST /apps/token {code, verifier}    the app's server swaps the code for its panel id and signing secret
  4. POST /apps/{publicId}/pack           the app's server sends its files (projects/app_pack.py), now and when they change
     GET  /apps/{publicId}                how its project stands, for the app's own admin page
     GET  /apps/{publicId}/activity       what its people had Kohda change, and what they used, for the same page

Everything about the project can be managed from the app's own admin page, so nobody there has to open Kohda:
     GET/PUT /apps/{publicId}/actions     what Kohda may do in the app: the switches, and approving new files
     GET/PUT /apps/{publicId}/settings    limits and tools for the app's chat (within the workspace's own settings)
     PUT  /apps/{publicId}/addresses      every address its people open it on, so its chat works on each of them
     GET  /apps/{publicId}/slack          the Slack workspaces the bot answers the app's people in
     POST /apps/{publicId}/slack/start    "Add to Slack": the address of Slack's Allow page, which leads back to the app's own page
     POST /apps/{publicId}/slack/{team}/call · /file      the app's server speaks as the bot (its own messages and threads)
     POST /apps/{publicId}/slack/{team}/welcome · DELETE /apps/{publicId}/slack/{team}
     POST /apps/{publicId}/slack/person/status · /start · /disconnect   one of the app's people and their own Slack account
     POST /apps/{publicId}/keys/{app}/connect · /disconnect    one of its people gave the app's server their key for Lob (or
                                           another app that takes a key): Kohda can use it too, as them
     POST /apps/connect                   steps 1 to 3 in one, for our own app: it has KOHDA_APP_CONNECT_KEY

3 needs both the code (which went through the browser) and the verifier (which never left the app's server). 4 is signed
in with the secret as a bearer token."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Annotated, Any, Literal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Query, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, StringConstraints

from kohda.api.deps import AdminSvc
from kohda.api.tracing import TracedRoute
from kohda.cloud import connections
from kohda.cloud.models import User, Workspace
from kohda.cloud.routes.projects import MAX_PROJECTS, approve_latest, switched
from kohda.cloud.security import Me, Repo, bearer, member_of
from kohda.cloud.settings import WorkspaceSettings, app_settings
from kohda.cloud.tokens import hash_token, safe_next
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.panel import remote
from kohda.panel import service as panels
from kohda.panel.repository import Panel
from kohda.projects import app_pack
from kohda.projects import service as projects
from kohda.projects.models import Project
from kohda.projects.repository import AppConnect, ProjectRepo
from kohda.slack import bot, install, people
from kohda.slack.client import Slack
from kohda.slack.store import Team

router = APIRouter(tags=["Apps"], route_class=TracedRoute)
CODE_SECONDS = 600
MAX_ADDRESSES = 20  # as many as the panel settings take
LOCAL = ("localhost", "127.0.0.1")


def _repo() -> ProjectRepo:
    found = projects.repo()
    if not found:
        raise KohdaError(501, "not_available", "Projects aren't available on this Kohda.")
    return found


def _origin(url: str) -> str | None:
    """https://app.example.com of an address (http only on this computer), or None."""
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if u.username or u.password or not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    if u.scheme != "https" and not (u.scheme == "http" and host in LOCAL):
        return None
    return f"{u.scheme}://{host}{f':{port}' if port else ''}"


class ConnectBody(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    appUrl: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
    callback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
    state: Annotated[str, StringConstraints(min_length=8, max_length=300)]
    challenge: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


@router.post("/workspaces/{workspace_id}/apps/connect", summary="Approve connecting an app (owner or admin)")
async def connect(workspace_id: str, body: ConnectBody, me: Me, r: Repo) -> dict:
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can connect an app.")
    origin, back = _origin(body.appUrl), urlsplit(body.callback)
    if not origin:
        raise KohdaError(400, "bad_app_url", "The app's address must start with https://.")
    if _origin(body.callback) != origin or back.query or back.fragment:  # the code only ever goes to the app they approved
        raise KohdaError(400, "bad_callback", "The app asked to send the answer to another address. Start again from the app.")
    existing = await _repo().projects(ws.id)
    if len(existing) >= MAX_PROJECTS and not any(p.kind == "app" and p.app_url == origin for p in existing):
        raise KohdaError(409, "too_many", f"A workspace can have up to {MAX_PROJECTS} projects.")
    code = secrets.token_urlsafe(32)
    await _repo().add_connect(AppConnect(workspace_id=ws.id, user_id=me.id, name=body.name, app_url=origin, challenge=body.challenge),
                              hash_token(code), CODE_SECONDS)
    return {"redirect": f"{origin}{back.path}?{urlencode({'code': code, 'state': body.state})}"}


class TokenBody(BaseModel):
    code: Annotated[str, StringConstraints(min_length=20, max_length=200)]
    verifier: Annotated[str, StringConstraints(min_length=32, max_length=200)]


@router.post("/apps/token", summary="The app's server swaps the one-time code for its signing secret")
async def token(body: TokenBody, r: Repo) -> dict:
    found = await _repo().take_connect(hash_token(body.code))
    if not found or not hmac.compare_digest(hashlib.sha256(body.verifier.encode()).hexdigest(), found.challenge):
        raise KohdaError(400, "bad_code", "This connection expired or was already used. Start again from the app.")
    ws = await r.workspace(found.workspace_id, found.user_id)
    if not ws or ws.role not in ("owner", "admin"):  # they may have lost that role since
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can connect an app.")
    return await _credentials(ws, found.user_id, found.name, found.app_url)


async def _credentials(ws: Workspace, user_id: str, name: str, app_url: str) -> dict:
    project = await _repo().app_project(ws.id, user_id, name, app_url)
    new = not await panels.repo().panel(project.id)
    panel = await panels.repo().create(project.id)
    if new:  # a connected app's own admin decides who sees the chat; connecting again keeps the owner's switch
        panel.open_to_users = True
    panel.enabled, panel.origins = True, sorted({*panel.origins, app_url})
    await panels.repo().save(panel)
    secret = await panels.repo().new_secret(project.id)
    web = settings().web_url.rstrip("/")
    return {"panelId": panel.public_id, "secret": secret, "projectId": project.id, "workspaceId": ws.id, "workspace": ws.name,
            "script": f"{web}/kohda-panel.js", "manageUrl": f"{web}/w/{ws.id}/projects/{project.id}"}


class DirectBody(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    appUrl: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
    adminEmail: Annotated[str, StringConstraints(strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")]
    adminName: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    panelId: Annotated[str, StringConstraints(max_length=100)] | None = None  # the one it had: connecting again


@router.post("/apps/connect", summary="Our own app connects from its server, with the setup key")
async def connect_with_key(body: DirectBody, r: Repo,
                           auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)] = None) -> dict:
    key = settings().app_connect_key
    if len(key) < 32:
        raise KohdaError(501, "not_set_up", "Kohda's server isn't set up for this yet.")
    if not auth or not hmac.compare_digest(key.encode(), auth.credentials.encode()):
        raise KohdaError(401, "bad_key", "Kohda's server didn't recognise this app. Its setup needs a look.")
    origin = _origin(body.appUrl)
    if not origin:
        raise KohdaError(400, "bad_app_url", "The app's address must start with https://.")
    # Back to the project it had, by its panel. Never found by address: any workspace can claim one.
    panel = await panels.repo().by_public_id(body.panelId) if body.panelId else None
    had = await _repo().project_by_id(panel.project_id) if panel else None
    if had and had.kind == "app" and had.app_url == origin:
        owner = next((m.user for m in await r.members(had.workspace_id) if m.role == "owner"), None)
        ws = await r.workspace(had.workspace_id, owner.id) if owner else None
        if owner and ws:
            return await _credentials(ws, owner.id, had.name, origin)
    admin = await r.member_by_email(body.adminEmail, body.adminName or body.adminEmail)
    return await _credentials(await r.create_workspace(admin.id, body.name), admin.id, body.name, origin)


async def _app(public_id: str, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)] = None) -> tuple[Project, Panel]:
    """The connected app itself, by its secret."""
    panel = await panels.repo().by_public_id(public_id) if auth else None
    secret = await panels.repo().secret(panel.project_id) if panel else None
    project = await _repo().project_by_id(panel.project_id) if panel else None
    if not (auth and panel and secret and project and project.kind == "app"
            and hmac.compare_digest(secret.encode(), auth.credentials.encode())):
        raise KohdaError(401, "not_connected", "This app isn't connected to Kohda any more. Connect it again.")
    return project, panel


App = Annotated[tuple[Project, Panel], Depends(_app)]


@router.post("/apps/{public_id}/pack", summary="The app sends its AGENT.md and skill files")
async def pack(body: app_pack.Pack, app: App) -> dict:
    project, panel = app
    try:
        out = await app_pack.receive(_repo(), project, body)
    except app_pack.PackError as e:
        raise KohdaError(400, "bad_pack", str(e)) from e
    fresh = await _repo().project_by_id(project.id)
    # Where the calls go is part of what was approved: it changes only together with the approved profile.
    if fresh and (out["status"] == "ready" or not fresh.approved_profile_id):
        prefix = app_pack.read(body)[0].api_prefix
        if panel.api_base != prefix:
            panel.api_base = prefix
            await panels.repo().save(panel)
    return out


@router.get("/apps/{public_id}", summary="How the app's project stands")
async def status(app: App) -> dict:
    project, panel = app
    use = project.approved_profile_id or project.latest_profile_id
    sp = await _repo().profile(project.id, use) if use else None
    return {"name": project.name, "status": projects.status_of(project, None), "enabled": panel.enabled,
            "skills": len(sp.profile.skills) if sp else 0, "actions": sum(sp.switches().values()) if sp else 0,
            "packAt": project.pack_at.isoformat() if project.pack_at else None,
            "manageUrl": f"{settings().web_url.rstrip('/')}/w/{project.workspace_id}/projects/{project.id}"}


@router.get("/apps/{public_id}/activity", summary="What the app's people had Kohda change, and what they used")
async def activity(app: App, svc: AdminSvc, days: Annotated[int, Query(ge=1, le=365)] = 30) -> dict:
    project, _ = app
    users = [f"{project.workspace_id}:{uid}" for uid in await panels.repo().app_user_ids(project.id)]  # as cloud_caller names them
    return {"actions": await svc.app_actions(users), "usage": await svc.usage(days, users)}


async def _actions(project: Project) -> dict:
    """The newest files' actions with their switches, and what they'd add to the approved ones."""
    repo = _repo()
    latest = await repo.profile(project.id, project.latest_profile_id) if project.latest_profile_id else None
    if not latest:
        return {"id": None, "approved": False, "first": True, "changes": [], "allowDeletes": False, "actions": []}
    approved = await repo.profile(project.id, project.approved_profile_id) if project.approved_profile_id else None
    on = latest.switches()
    return {"id": latest.id, "approved": latest.id == project.approved_profile_id, "first": approved is None,
            "changes": app_pack.widened(approved.profile, latest.profile) if approved and approved.id != latest.id else [],
            "allowDeletes": latest.edits.allow_deletes,
            "actions": [{"key": e.key, "method": e.method, "path": e.path, "skill": e.summary, "blocked": e.blocked,
                         "roles": e.roles, "on": on[e.key]} for e in latest.profile.endpoints]}


@router.get("/apps/{public_id}/actions", summary="What Kohda may do in the app")
async def actions(app: App) -> dict:
    return await _actions(app[0])


class ActionsBody(BaseModel):
    id: str  # the files they looked at: newer ones need another look
    switches: dict[str, bool] = Field(default_factory=dict, max_length=app_pack.MAX_ACTIONS)
    allowDeletes: bool | None = None
    approve: bool = False


@router.put("/apps/{public_id}/actions", summary="Switch the app's actions on or off, and approve its files")
async def save_actions(body: ActionsBody, app: App) -> dict:
    project, _ = app
    repo = _repo()
    sp = await repo.profile(project.id, body.id) if body.id == project.latest_profile_id else None
    if not sp:
        raise KohdaError(409, "not_latest", "The app sent newer skills since. Look at those first.")
    switches, allow = switched(sp, body.switches, body.allowDeletes)
    # Kohda knows no person here: the app's own log says which of its admins it was.
    await repo.save_edits(project.id, sp.id, sp.edits.model_copy(update={"endpoint_switches": switches, "allow_deletes": allow}),
                          project.created_by)
    if body.approve:
        await approve_latest(repo, project, sp.id, project.created_by)
    return await _actions(await repo.project_by_id(project.id) or project)


async def _settings(r, project: Project) -> dict:
    saved = await r.workspace_settings(project.workspace_id)
    return {"settings": app_settings(saved, project.id).model_dump(), "workspace": WorkspaceSettings(**saved).model_dump()}


@router.get("/apps/{public_id}/settings", summary="Limits and tools for the app's chat, and the workspace's (which always hold)")
async def read_settings(app: App, r: Repo) -> dict:
    return await _settings(r, app[0])


@router.put("/apps/{public_id}/settings", summary="Change the limits and tools for the app's chat")
async def save_settings(body: WorkspaceSettings, app: App, r: Repo) -> dict:
    await r.save_app_settings(app[0].workspace_id, app[0].id, body.model_dump())
    return await _settings(r, app[0])


class AddressesBody(BaseModel):
    addresses: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = Field(max_length=50)


@router.put("/apps/{public_id}/addresses", summary="Every address the app's people open it on")
async def save_addresses(body: AddressesBody, app: App) -> dict:
    """Only adds: the owner may have allowed others by hand. One that can't be used (http on another computer) is left out."""
    _, panel = app
    new = [o for o in dict.fromkeys(_origin(a) for a in body.addresses) if o and o not in panel.origins]
    if new:
        panel.origins = sorted([*panel.origins, *new[:max(0, MAX_ADDRESSES - len(panel.origins))]])
        panel.waiting_origins = [o for o in panel.waiting_origins if o not in panel.origins]
        await panels.repo().save(panel)
    return {"addresses": panel.origins}


# ---------------------------------------------------------------- Slack


@router.get("/apps/{public_id}/slack", summary="The Slack workspaces the bot answers the app's people in")
async def slack(app: App) -> dict:
    project, _ = app
    teams = [t for t in await bot.repo().teams(project.workspace_id) if t.project_id == project.id]
    return {"canConnect": install.ready(), "ready": await remote.ready(project.id),
            "workspaces": [{"teamId": t.team_id, "teamName": t.team_name, "welcomed": t.welcomed,
                            "createdAt": t.created_at.isoformat() if t.created_at else None} for t in teams]}


class SlackBody(BaseModel):
    back: Annotated[str, StringConstraints(max_length=200, pattern=r"^/[\w/-]*$")]  # the app's page to come back to


@router.post("/apps/{public_id}/slack/start", summary="Add to Slack: the address of Slack's Allow page")
async def slack_start(body: SlackBody, app: App) -> dict:
    project, _ = app
    if not install.ready():
        raise KohdaError(409, "slack_off", "Slack isn't set up on Kohda's server yet. Ask the person who runs it.")
    if not await remote.ready(project.id):
        raise KohdaError(409, "app_not_ready", "Approve what Kohda may do first, then add it to Slack.")
    return {"url": install.start(project.workspace_id, project.created_by or "", project.id, safe_next(body.back))}


class Person(BaseModel):
    """One of the app's people, as its server knows them (the same as in the chat's sign-in token)."""

    id: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")]
    name: Annotated[str, StringConstraints(max_length=200)] = ""
    role: Annotated[str, StringConstraints(max_length=60)] = ""


class PersonStart(Person):
    back: Annotated[str, StringConstraints(max_length=200, pattern=r"^/[\w/-]*(\?[\w=&-]*)?$")]  # the app's page to come back to


async def _person(project: Project, p: Person) -> User:
    return await panels.repo().app_user(project.id, p.id, p.email, p.name or p.email, p.role, True)


async def _own_slack(project: Project, me: User, r: Repo) -> dict:
    mine = next((c for c in await r.connections(project.workspace_id, me.id) if c.provider == "slack"), None)
    return {"available": connections.available("slack"), "workspaces": [t.team_name or t.team_id for t in await people.teams_of(project)],
            "connection": {"account": mine.account, "connectedAt": mine.created_at.isoformat(), "reconnect": mine.reconnect} if mine else None}


@router.post("/apps/{public_id}/slack/person/status", summary="Whether one of the app's people connected their own Slack")
async def person_slack(body: Person, app: App, r: Repo) -> dict:
    return await _own_slack(app[0], await _person(app[0], body), r)


@router.post("/apps/{public_id}/slack/person/start", summary="The address of Slack's Allow page for one of the app's people")
async def person_slack_start(body: PersonStart, app: App) -> dict:
    if not connections.available("slack"):
        raise KohdaError(409, "slack_off", "Slack isn't set up on Kohda's server yet. Ask the person who runs it.")
    try:
        return {"url": await people.start(app[0], await _person(app[0], body), body.back, in_app=True)}
    except connections.ConnectError as why:
        raise KohdaError(409, "no_slack_workspace", str(why)) from why


@router.post("/apps/{public_id}/slack/person/disconnect", summary="Forget their own Slack account")
async def person_slack_disconnect(body: Person, app: App, r: Repo) -> dict:
    me = await _person(app[0], body)
    await people.disconnect(app[0], me, r)
    return await _own_slack(app[0], me, r)


class PersonKeys(Person):
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]
    second: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


def _key_app(app: str) -> str:
    if app not in connections.APPS or connections.APPS[app].kind != "key":
        raise KohdaError(404, "not_found", "No such app to connect with a key.")
    return app


@router.post("/apps/{public_id}/keys/{service}/connect", summary="Keep a key one of the app's people gave the app's server")
async def person_key(service: str, body: PersonKeys, app: App, r: Repo) -> dict:
    name = _key_app(service)
    if not connections.available(name):
        raise KohdaError(501, "not_configured", f"Connecting {connections.LABELS[name]} isn't set up on this Kohda.")
    try:
        account, keep = await connections.check_keys(name, body.key, body.second)
    except connections.ConnectError as why:
        raise KohdaError(400, "key_rejected", str(why)) from why
    me = await _person(app[0], body)
    await r.save_connection(app[0].workspace_id, me.id, name, account, "", keep, settings().token_key)
    return {"account": account}


@router.post("/apps/{public_id}/keys/{service}/disconnect", summary="Forget that key")
async def person_key_gone(service: str, body: Person, app: App, r: Repo) -> dict:
    me = await _person(app[0], body)
    return {"removed": await r.delete_connection(app[0].workspace_id, me.id, _key_app(service), None)}


async def _slack_team(app: App, team: str) -> Team:
    found = await bot.repo().team(team)
    if not found or found.project_id != app[0].id:
        raise KohdaError(409, "not_added", "Kohda isn't in that Slack workspace any more.")
    return found


SlackTeam = Annotated[Team, Depends(_slack_team)]


@router.post("/apps/{public_id}/slack/{team}/welcome", summary="Send the welcome messages again")
async def slack_welcome(team: SlackTeam, r: Repo) -> dict:
    return {"sent": await install.welcome(team.team_id, r)}


class SlackCall(BaseModel):
    """What an app's server may do as the bot: write its own messages, and see who it's talking to."""

    method: Literal["chat.postMessage", "chat.update", "conversations.open", "conversations.replies", "users.info",
                    "users.lookupByEmail", "reactions.add", "reactions.remove", "auth.test"]
    body: dict[str, Any] = Field(default_factory=dict)
    form: bool = False


@router.post("/apps/{public_id}/slack/{team}/call", summary="The app's server makes one Slack call as the bot")
async def slack_call(body: SlackCall, team: SlackTeam) -> dict:
    slack = Slack(await bot.token_for(team.team_id))
    # People who connected their own Slack are known by that account, also when its email isn't the one they have in the app.
    if body.method == "users.lookupByEmail" and (user := await bot.repo().linked_slack_user(team.team_id, str(body.body.get("email") or ""))):
        return await slack.call("users.info", {"user": user}, form=True)
    answer = await slack.call(body.method, body.body, form=body.form)  # Slack's own answer, errors too
    if body.method == "users.info" and answer.get("ok") and (email := await bot.repo().linked_email(team.team_id, str(body.body.get("user") or ""))):
        answer = {**answer, "user": {**(answer.get("user") or {}), "profile": {**((answer.get("user") or {}).get("profile") or {}), "email": email}}}
    return answer


class SlackFile(BaseModel):
    url: Annotated[str, StringConstraints(max_length=2000, pattern=r"^https://files\.slack\.com/")]


@router.post("/apps/{public_id}/slack/{team}/file", summary="A picture someone posted to the bot")
async def slack_file(body: SlackFile, team: SlackTeam) -> Response:
    data = await Slack(await bot.token_for(team.team_id)).download({"url_private": body.url}, 5 * 1024 * 1024)
    if data is None:
        raise KohdaError(409, "no_file", "Slack didn't give that file.")
    return Response(data, media_type="application/octet-stream")


@router.delete("/apps/{public_id}/slack/{team}", summary="Remove the bot from a Slack workspace")
async def slack_remove(team: SlackTeam) -> dict:
    return {"removed": await install.remove(team.team_id, revoke=True)}
