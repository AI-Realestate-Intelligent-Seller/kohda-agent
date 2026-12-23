"""Inviting people to a workspace by email. Owner or admin: POST /workspaces/{id}/invites {email, role} (only the
owner invites admins) · GET /workspaces/{id}/invites · DELETE /workspaces/{id}/invites/{inviteId}.
The person invited: GET /invites/{token} (who invited them to what; no sign-in needed) ·
POST /invites/{token}/accept (signed in with the invited email)."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import mail
from kohda.cloud.models import Invite, InviteRole, now
from kohda.cloud.routes.views import workspace_view
from kohda.cloud.security import Me, Repo, member_of
from kohda.cloud.tokens import hash_token, new_session_token
from kohda.core.config import settings
from kohda.core.errors import KohdaError

router = APIRouter(tags=["Invites"], route_class=TracedRoute)
INVITE_DAYS = 7
MAX_OPEN = 100  # open invites per workspace


Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254,
                                        pattern=r"^[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+$")]


class InviteBody(BaseModel):
    email: Email
    role: InviteRole = "member"


def invite_view(i: Invite) -> dict:
    return {"id": i.id, "email": i.email, "role": i.role, "invitedBy": i.invited_by, "createdAt": i.created_at.isoformat(),
            "expiresAt": i.expires_at.isoformat()}


@router.post("/workspaces/{workspace_id}/invites", status_code=201, summary="Invite someone by email (owner or admin)")
async def invite(workspace_id: str, body: InviteBody, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can invite people.")
    if body.role == "admin" and ws.role != "owner":
        raise KohdaError(403, "forbidden", "Only the workspace's owner can invite admins.")
    email = body.email
    if any(m.user.email.lower() == email for m in await r.members(ws.id)):
        raise KohdaError(409, "already_member", "That person is already in this workspace.")
    if len(await r.invites(ws.id)) >= MAX_OPEN:
        raise KohdaError(409, "too_many", f"This workspace has {MAX_OPEN} open invites. Cancel some first.")
    token, token_hash = new_session_token()
    made = await r.add_invite(ws.id, email, body.role, token_hash, me.id, now() + timedelta(days=INVITE_DAYS))
    link = f"{settings().web_url.rstrip('/')}/join/{token}"
    emailed = await mail.send(mail.invite_mail(email, ws.name, me.name or me.email, body.role, link, INVITE_DAYS))
    # The link goes back to the inviter too, so they can send it another way (or when email is off).
    return {"invite": invite_view(made), "emailed": emailed, "link": link}


@router.get("/workspaces/{workspace_id}/invites", summary="Open invites (owner or admin)")
async def open_invites(workspace_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can see invites.")
    return [invite_view(i) for i in await r.invites(ws.id)]


@router.delete("/workspaces/{workspace_id}/invites/{invite_id}", status_code=204, summary="Cancel an invite")
async def cancel(workspace_id: str, invite_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can cancel invites.")
    if not await r.revoke_invite(ws.id, invite_id):
        raise KohdaError(404, "not_found", "No such invite.")


async def _usable(token: str, r) -> Invite:
    found = await r.invite_by_token(hash_token(token)) if 20 <= len(token) <= 100 else None
    if not found:
        raise KohdaError(404, "not_found", "This invite link isn't valid. Ask for a new one.")
    if found.accepted_at is not None:
        raise KohdaError(410, "used", "This invite has already been used.")
    if not found.open:
        raise KohdaError(410, "expired", "This invite has expired. Ask for a new one.")
    return found


@router.get("/invites/{token}", summary="What an invite link is for")
async def read_invite(token: str, r: Repo):
    i = await _usable(token, r)
    return {"workspaceName": i.workspace_name, "email": i.email, "role": i.role, "invitedBy": i.invited_by,
            "expiresAt": i.expires_at.isoformat()}


@router.post("/invites/{token}/accept", summary="Join the workspace an invite is for")
async def accept(token: str, me: Me, r: Repo):
    i = await _usable(token, r)
    if me.email.lower() != i.email.lower():
        raise KohdaError(403, "wrong_email", f"This invite is for {i.email}. Sign in with that email to accept it.")
    await r.accept_invite(i, me.id)
    return workspace_view(await member_of(i.workspace_id, me, r))
