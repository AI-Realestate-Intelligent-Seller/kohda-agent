"""Connected accounts. GET /connections/{app}/start?workspace=…&next=… (a browser redirect to Google or GitHub;
they come back through /auth/{provider}/callback, routes/auth.py) · GET /workspaces/{id}/connections (the person's own)
· POST /workspaces/{id}/connections/{app} (an API key) · DELETE /workspaces/{id}/connections/{app}."""

from __future__ import annotations

import logging
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import connections
from kohda.cloud.models import Tokens
from kohda.cloud.routes.auth import STATE_COOKIE, _cookie, _state_path
from kohda.cloud.security import Me, Repo, current_user, member_of, session_cookie
from kohda.cloud.tokens import read_state, safe_next, sign_state
from kohda.core.config import settings
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.cloud.connections")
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


@router.get("/connections/{app}/start", summary="Connect an app that signs in (Google's, GitHub, dotloop): a redirect")
async def start(app: str, workspace: str, r: Repo, next: str = "/", ticket: str = "",  # noqa: A002 - the query parameter's name
                session: Annotated[str | None, Depends(session_cookie)] = None):
    """Signed in by the cookie, or (a chat panel's popup, which has no cookie) by a ticket from the chat's Connect
    button: signed by Kohda for this person and workspace, good for 10 minutes."""
    name = _app(app)
    me = await _from_ticket(ticket, workspace, r) if ticket else await current_user(r, session)
    ws = await member_of(workspace, me, r, panel=True)
    nonce = secrets.token_urlsafe(16)
    back = safe_next(next if next != "/" else f"/w/{ws.id}/settings")
    state = sign_state({"p": connections.APPS[name].oauth, "app": name, "n": nonce, "next": back, "connect": ws.id,
                        "u": me.id, **({"pt": 1} if ticket or name == "slack" else {})})
    response = RedirectResponse(connections.authorize_url(name, state), status_code=302)
    _cookie(response, STATE_COOKIE, nonce, 600, path=_state_path())
    return response


@router.get("/workspaces/{workspace_id}/connections", summary="The apps this person connected in a workspace")
async def mine(workspace_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r, panel=True)
    linked = {c.provider: c for c in await r.connections(ws.id, me.id)}
    mine = [{"provider": name, "group": app.oauth, "kind": app.kind, "label": app.label, "what": app.what, "help": app.help,
             "available": connections.available(name), "account": linked[name].account if name in linked else None,
             "connectedAt": linked[name].created_at.isoformat() if name in linked else None}
            for name, app in connections.APPS.items()]
    soon = [{"provider": name, "group": name, "kind": "soon", "label": label, "what": what, "help": "", "available": False,
             "account": None, "connectedAt": None} for name, (label, what) in connections.SOON.items()]
    return mine + soon


class ApiKey(BaseModel):
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]


@router.post("/workspaces/{workspace_id}/connections/{app}", summary="Connect an app with an API key (Follow Up Boss, Lofty)")
async def connect_with_key(workspace_id: str, app: str, body: ApiKey, me: Me, r: Repo):
    """The key is checked with the service first, then kept encrypted like a token."""
    name = _app(app, "key")
    ws = await member_of(workspace_id, me, r, panel=True)
    try:
        account = await connections.verify_key(name, body.key)
    except connections.ConnectError as why:
        raise KohdaError(400, "key_rejected", str(why)) from why
    await r.save_connection(ws.id, me.id, name, account, "", Tokens(access=body.key, refresh=None, expires_at=None),
                            settings().token_key)
    log.info("connected %s (key) for %s in %s", name, me.id, ws.id)
    return {"provider": name, "account": account}


@router.delete("/workspaces/{workspace_id}/connections/{app}", status_code=204, summary="Disconnect an app")
async def disconnect(workspace_id: str, app: str, me: Me, r: Repo):
    """Kohda deletes its copy of the access (a pasted key too). It doesn't revoke at Google: that drops the whole grant,
    which would cut off the person's other Google apps too (they can remove Kohda in their Google account's permissions).
    dotloop's approval is revoked."""
    ws = await member_of(workspace_id, me, r, panel=True)
    if app not in connections.APPS:
        raise KohdaError(404, "not_found", "No such app.")
    tokens = (await r.connection_tokens(ws.id, me.id, app, settings().token_key)
              if app == "dotloop" and settings().token_key else None)
    if not await r.delete_connection(ws.id, me.id, app):
        raise KohdaError(404, "not_found", "That app isn't connected.")
    if tokens:  # dotloop: one approval per connection, so revoking it touches nothing else. Best effort.
        await connections.revoke_dotloop(tokens.access)
    log.info("disconnected %s for %s in %s", app, me.id, ws.id)
