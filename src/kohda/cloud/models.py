"""What standalone Kohda keeps about people and workspaces."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

Role = Literal["owner", "admin", "member"]
ROLES: tuple[Role, ...] = ("owner", "admin", "member")
Provider = Literal["google", "github", "dev"]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str
    avatar_url: str | None = None
    # A user of an onboarded app's chat panel (Phase 5): tied to that one project, never a workspace member.
    panel_project: str | None = None
    app_role: str = ""
    email_verified: bool = False  # a panel user's: vouched for by the app's server or its sign-in service


@dataclass(frozen=True)
class Profile:
    """What a sign-in provider told us about the person. Only a verified email is ever passed on."""

    provider: Provider
    subject: str
    email: str
    name: str
    avatar_url: str | None = None


@dataclass(frozen=True)
class Workspace:
    id: str
    name: str
    role: Role  # the asking person's role in it
    created_at: datetime


@dataclass(frozen=True)
class Member:
    user: User
    role: Role
    joined_at: datetime


UploadSource = Literal["upload", "kohda"]


@dataclass(frozen=True)
class Upload:
    id: str
    name: str
    mime_type: str
    size: int
    source: UploadSource
    created_at: datetime


InviteRole = Literal["admin", "member"]


@dataclass(frozen=True)
class Invite:
    id: str
    workspace_id: str
    workspace_name: str
    email: str
    role: InviteRole
    invited_by: str | None  # the inviter's name
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None = None

    @property
    def open(self) -> bool:
        return self.accepted_at is None and self.expires_at > now()


ConnectorProvider = Literal["gmail", "google_calendar", "google_drive", "github", "followupboss", "lofty", "dotloop", "slack"]


@dataclass(frozen=True)
class Connection:
    """A connected account as the app shows it (never its tokens)."""

    provider: ConnectorProvider
    account: str
    scopes: str
    created_at: datetime


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str | None
    expires_at: datetime | None

