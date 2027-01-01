"""What standalone Kohda keeps about people and workspaces."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

Role = Literal["owner", "admin", "member"]
ROLES: tuple[Role, ...] = ("owner", "admin", "member")
Provider = Literal["google", "github"]
TERMS_VERSION = "2027-01-01"  # the Terms and Conditions people accept (web/src/features/legal/TermsPage.tsx)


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
    onboarded: bool = False  # answered (or skipped) the welcome questions
    terms_accepted: bool = False
    about: dict = field(default_factory=dict, hash=False)  # their welcome answers (routes/onboarding.py)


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
    team_size: str = ""  # from the welcome questions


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


ConnectorProvider = Literal["gmail", "google_calendar", "google_drive", "github", "followupboss", "lofty", "lob", "dotloop", "slack", "supabase",
                            "firebase", "outlook_mail", "outlook_calendar", "onedrive"]
# a person can connect several accounts of these; the rest keep one
MULTI = ("gmail", "google_calendar", "google_drive", "outlook_mail", "outlook_calendar", "onedrive")


@dataclass(frozen=True)
class Connection:
    """A connected account as the app shows it (never its tokens)."""

    provider: ConnectorProvider
    account: str
    scopes: str
    created_at: datetime
    default: bool = True  # the account used when none is named (one per app)
    reconnect: bool = False  # its access stopped working (it couldn't be refreshed): the person connects it again


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str | None
    expires_at: datetime | None
    account: str = field(default="", compare=False)  # whose they are, when read back

