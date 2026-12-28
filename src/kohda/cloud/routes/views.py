"""How people, workspaces and members look in API answers (camelCase, like the rest of Kohda's API)."""

from __future__ import annotations

from kohda.cloud.models import Member, User, Workspace


def user_view(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "avatarUrl": u.avatar_url}


def workspace_view(w: Workspace) -> dict:
    return {"id": w.id, "name": w.name, "role": w.role, "createdAt": w.created_at.isoformat(), "teamSize": w.team_size}


def member_view(m: Member) -> dict:
    return {**user_view(m.user), "role": m.role, "joinedAt": m.joined_at.isoformat()}
