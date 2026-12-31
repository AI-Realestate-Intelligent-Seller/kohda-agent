"""Who is asking, in cloud mode.

  kohda_session cookie   the signed-in person (a random token; the database keeps only its hash)
  Authorization: Bearer  the same kind of session token, from an app's chat panel (Phase 5: an iframe has no cookie)
  X-Kohda-Workspace      on chat and file routes: which of their workspaces (or ?workspace= on links)

cloud_caller replaces api.security.caller for every chat route (app.py), so the engine gets a Caller as before: the
workspace member, with id "<workspace id>:<user id>" and their workspace role.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import (
    APIKeyCookie,
    APIKeyHeader,
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from kohda.cloud.models import User, Workspace
from kohda.cloud.repository import CloudRepo
from kohda.cloud.tokens import hash_token
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError

SESSION_COOKIE = "kohda_session"
STATE_COOKIE = "kohda_sign_in"

session_cookie = APIKeyCookie(name=SESSION_COOKIE, scheme_name="Session", auto_error=False,
                              description="Set by signing in (/auth/{provider}/start).")
bearer = HTTPBearer(auto_error=False, scheme_name="Panel session",
                    description="A chat panel's session token (POST /panel/{publicId}/session).")
workspace_header = APIKeyHeader(name="X-Kohda-Workspace", scheme_name="X-Kohda-Workspace", auto_error=False,
                                description="The workspace the question is in (one of the person's, from GET /workspaces).")


def repo(request: Request) -> CloudRepo:
    return request.app.state.cloud


Repo = Annotated[CloudRepo, Depends(repo)]


async def current_user(r: Repo, token: Annotated[str | None, Depends(session_cookie)] = None,
                       auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)] = None) -> User:
    # The bearer first: an app's chat panel names its own session, and on the same site as Kohda (localhost, or one
    # company's domain) the browser also sends the cookie of whoever is signed in to Kohda.
    token = auth.credentials if auth else token
    user = await r.session_user(hash_token(token)) if token else None
    if not user:
        raise KohdaError(401, "unauthorized", "Please sign in.")
    return user


Me = Annotated[User, Depends(current_user)]


async def member_of(workspace_id: str, me: User, r: CloudRepo, *, panel: bool = False) -> Workspace:
    """Their workspace. An app's panel user (`panel=True` routes only: chat, files, voice, connections) is let into
    the workspace of the project their panel belongs to, as role "panel": never its members, projects or settings."""
    if me.panel_project:
        found = await _panel_workspace(workspace_id, me) if panel else None
        if not found:
            raise KohdaError(404, "not_found", "No such workspace.")
        from kohda.panel import access

        if not await access.allowed(workspace_id, me, r):  # switched off for the app's users, or no longer a member
            raise KohdaError(403, "team_only", access.CLOSED)
        return found
    found = await r.workspace(workspace_id, me.id) if workspace_id else None
    if not found:
        raise KohdaError(404, "not_found", "No such workspace.")
    return found


async def current_member(me: Me, r: Repo, workspace_id: Annotated[str | None, Depends(workspace_header)] = None,
                         workspace: str | None = None) -> tuple[User, Workspace]:
    """The signed-in person and the workspace named by X-Kohda-Workspace (one of theirs). Links that can't send a
    header (an <img>, a download) name it as ?workspace= instead."""
    workspace_id = workspace_id or workspace
    if not workspace_id:
        raise KohdaError(400, "workspace_required", "Pick a workspace (X-Kohda-Workspace).")
    return me, await member_of(workspace_id, me, r, panel=True)


InWorkspace = Annotated[tuple[User, Workspace], Depends(current_member)]


async def cloud_caller(member: InWorkspace, r: Repo) -> Caller:
    me, ws = member
    if ws.role == "panel":  # role "app:<their role in the app>" never equals a workspace role (owner, admin…)
        coder = await coder_of(ws.id, me, r)
        return Caller(id=f"{ws.id}:{me.id}", name=me.name, email=me.email, role=f"app:{me.app_role}", headers={},
                      channel="panel", panel_project=me.panel_project or "",
                      coder=coder.user.id if coder else "", coder_role=coder.role if coder else "",
                      email_verified=me.email_verified)
    return Caller(id=f"{ws.id}:{me.id}", name=me.name, email=me.email, role=ws.role, headers={}, channel="web")


async def coder_of(workspace_id: str, me: User, r: CloudRepo):
    """The workspace owner or admin this app user is, by a verified email (the owner's choice: only they may ask for
    code changes from the app's chat)."""
    if not (me.email_verified and me.email):
        return None
    email = me.email.strip().lower()
    return next((m for m in await r.members(workspace_id)
                 if m.role in ("owner", "admin") and (m.user.email or "").strip().lower() == email), None)


async def _panel_workspace(workspace_id: str, me: User) -> Workspace | None:
    from kohda.projects import service as projects

    pr = projects.repo()
    project = await pr.project(workspace_id, me.panel_project) if pr and workspace_id and me.panel_project else None
    return Workspace(id=workspace_id, name=project.name, role="panel", created_at=project.created_at) if project else None  # type: ignore[arg-type]
