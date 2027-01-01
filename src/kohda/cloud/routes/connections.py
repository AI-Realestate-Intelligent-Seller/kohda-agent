"""Connected accounts. GET /connections/{app}/start?workspace=…&next=… (a browser redirect to Google or GitHub;
they come back through /auth/{provider}/callback, routes/auth.py) · GET /workspaces/{id}/connections (the person's own)
· POST /workspaces/{id}/connections/{app} (an API key) · PUT /workspaces/{id}/connections/{app}/default (which of
several Google accounts Kohda uses first) · DELETE /workspaces/{id}/connections/{app}?account=…."""

from __future__ import annotations

import logging
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import connections, oauth
from kohda.cloud.models import Connection, User, Workspace
from kohda.cloud.routes.auth import STATE_COOKIE, _cookie, _state_path, _web
from kohda.cloud.security import Me, Repo, current_user, member_of, session_cookie
from kohda.cloud.tokens import read_state, safe_next, sign_state
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.projects import service as projects
from kohda.slack import people

log = logging.getLogger("kohda.cloud.connections")
ONLY_ADMINS = "Only an owner or admin can connect Slack."
router = APIRouter(tags=["Connections"], route_class=TracedRoute)


def _app(name: str, kind: str = "oauth") -> str:
    if name not in connections.APPS or connections.APPS[name].kind != kind:
        raise KohdaError(404, "not_found", "No such app to connect.")
    if not connections.available(name):
        raise KohdaError(501, "not_configured", f"Connecting {connections.LABELS[name]} isn't set up on this Kohda.")
    return name


async def _from_ticket(ticket: str, workspace: str, r: Repo):
    data = read_state(ticket)
    user = await r.user(str(data.get("u"))) if data and data.get("t") == "connect" and data.get("w") == workspace else None
    if not user:
        raise KohdaError(401, "unauthorized", "This Connect link has expired. Ask again in the chat.")
    return user


def _role(me: User, ws: Workspace) -> str:
    return me.app_role if me.panel_project else ws.role


@router.get("/connections/{app}/start", summary="Connect an app that signs in (Google's, Microsoft's, GitHub, dotloop): a redirect")
async def start(app: str, workspace: str, r: Repo, next: str = "/", ticket: str = "",  # noqa: A002 - the query parameter's name
                session: Annotated[str | None, Depends(session_cookie)] = None):
    """Signed in by the cookie, or (a chat panel's popup, which has no cookie) by a ticket from the chat's Connect
    button: signed by Kohda for this person and workspace, good for 10 minutes."""
    name = _app(app)
    me = await _from_ticket(ticket, workspace, r) if ticket else await current_user(r, session)
    ws = await member_of(workspace, me, r, panel=True)
    if not connections.may_connect(name, _role(me, ws)):
        raise KohdaError(403, "forbidden", ONLY_ADMINS)
    if name == "slack" and me.panel_project:  # an app's person: only their own access, in the app's own Slack workspace
        project = await projects.repo().project_by_id(me.panel_project) if projects.repo() else None
        try:
            if not project:
                raise connections.ConnectError(people.NO_TEAM)
            return RedirectResponse(await people.start(project, me, next, in_app=False), status_code=302)
        except connections.ConnectError as why:
            return RedirectResponse(_web(safe_next(next), connect_error=str(why)), status_code=302)
    nonce = secrets.token_urlsafe(16)
    back = safe_next(next if next != "/" else f"/w/{ws.id}/settings")
    state = sign_state({"p": connections.APPS[name].oauth, "app": name, "n": nonce, "next": back, "connect": ws.id,
                        "u": me.id, **({"pt": 1} if ticket or name == "slack" else {}),
                        **({"r": connections.slack_redirect()} if name == "slack" else {})})
    response = RedirectResponse(connections.authorize_url(name, state), status_code=302)
    _cookie(response, STATE_COOKIE, nonce, 600, path=_state_path())
    return response


@router.get("/workspaces/{workspace_id}/connections", summary="The apps this person connected in a workspace")
async def mine(workspace_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r, panel=True)
    linked: dict[str, list[Connection]] = {}
    for c in await r.connections(ws.id, me.id):  # each app's default account first
        linked.setdefault(c.provider, []).append(c)
    mine = [{"provider": name, "group": app.oauth, "kind": app.kind, "label": app.label, "what": app.what, "help": app.help, "second": app.second,
             "available": connections.available(name), "account": linked[name][0].account if name in linked else None,
             "connectedAt": linked[name][0].created_at.isoformat() if name in linked else None,
             "several": connections.several(name),
             **({"orgAccess": oauth.github_org_access()} if name == "github" else {}),
             "reconnect": any(c.reconnect for c in linked.get(name, [])),  # its access stopped working
             "accounts": [{"account": c.account, "default": i == 0, "connectedAt": c.created_at.isoformat(),
                           "reconnect": c.reconnect} for i, c in enumerate(linked.get(name, []))]}
            for name, app in connections.APPS.items() if name in linked or connections.may_connect(name, _role(me, ws))]
    soon = [{"provider": name, "group": name, "kind": "soon", "label": label, "what": what, "help": "", "available": False,
             "account": None, "connectedAt": None, "several": False, "reconnect": False, "accounts": []} for name, (label, what) in connections.SOON.items()]
    return mine + soon


@router.post("/workspaces/{workspace_id}/connections/{app}/link", summary="Where an app's chat panel sends its Connect popup")
async def link(workspace_id: str, app: str, me: Me, r: Repo) -> dict[str, str]:
    """The popup has no session cookie, so the address carries a 10-minute ticket for this person. Only for a panel's
    people: in Kohda's own web app the browser is signed in."""
    name = _app(app)
    ws = await member_of(workspace_id, me, r, panel=True)
    if not me.panel_project:
        raise KohdaError(404, "not_found", "Only for an app's chat panel.")
    if not connections.may_connect(name, _role(me, ws)):
        raise KohdaError(403, "forbidden", ONLY_ADMINS)
    return {"url": connections.start_link(ws.id, "/panel/connected", user_id=me.id)[name]}


class ApiKey(BaseModel):
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]
    second: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""  # Lob's live key


@router.post("/workspaces/{workspace_id}/connections/{app}", summary="Connect an app with an API key (Follow Up Boss, Lofty, Lob)")
async def connect_with_key(workspace_id: str, app: str, body: ApiKey, me: Me, r: Repo):
    """The key is checked with the service first, then kept encrypted like a token."""
    name = _app(app, "key")
    ws = await member_of(workspace_id, me, r, panel=True)
    try:
        account, keep = await connections.check_keys(name, body.key, body.second)
    except connections.ConnectError as why:
        raise KohdaError(400, "key_rejected", str(why)) from why
    await r.save_connection(ws.id, me.id, name, account, "", keep, settings().token_key)
    log.info("connected %s (key) for %s in %s", name, me.id, ws.id)
    return {"provider": name, "account": account}


class Account(BaseModel):
    account: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]


@router.put("/workspaces/{workspace_id}/connections/{app}/default", status_code=204, summary="Choose an app's default account")
async def make_default(workspace_id: str, app: str, body: Account, me: Me, r: Repo):
    """The account Kohda uses when the person doesn't name one."""
    ws = await member_of(workspace_id, me, r, panel=True)
    if not await r.default_connection(ws.id, me.id, app, body.account):
        raise KohdaError(404, "not_found", "That account isn't connected.")


@router.delete("/workspaces/{workspace_id}/connections/{app}", status_code=204, summary="Disconnect an app, or one of its accounts")
async def disconnect(workspace_id: str, app: str, me: Me, r: Repo, account: str | None = None):
    """One account, or (without a name) all of the app's. Kohda deletes its copy of the access (a pasted key too). It doesn't revoke at Google: that drops the whole grant,
    which would cut off the person's other Google apps too (they can remove Kohda in their Google account's permissions).
    Microsoft has no way to revoke one app's access either (they can remove Kohda at myapps.microsoft.com or
    account.live.com/consent/Manage). dotloop's approval is revoked."""
    ws = await member_of(workspace_id, me, r, panel=True)
    if app not in connections.APPS:
        raise KohdaError(404, "not_found", "No such app.")
    if app == "slack" and me.panel_project:
        project = await projects.repo().project_by_id(me.panel_project) if projects.repo() else None
        if not project or not await people.disconnect(project, me, r):
            raise KohdaError(404, "not_found", "That app isn't connected.")
        return
    tokens = (await r.connection_tokens(ws.id, me.id, app, settings().token_key)
              if app == "dotloop" and settings().token_key else None)
    if not await r.delete_connection(ws.id, me.id, app, account):
        raise KohdaError(404, "not_found", "That app isn't connected.")
    if tokens:  # dotloop: one approval per connection, so revoking it touches nothing else. Best effort.
        await connections.revoke_dotloop(tokens.access)
    log.info("disconnected %s for %s in %s", app, me.id, ws.id)
