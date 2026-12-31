"""Who may use Kohda inside an onboarded app.

The owner's switch "Allow other users to use Kohda in this project" (Panel.open_to_users):
  on    everyone who is signed in to the app
  off   only members of the project's Kohda workspace who also have an account in the app. The person who onboarded it
        is one of them. They are matched by email, and only a verified one counts: a page can say any address. When the
        app's sign-in doesn't vouch for the email (Clerk, by default), they type a code from that inbox, once.
Asked when the chat opens and again on every request, so switching it off or removing a member works at once.
"""

from __future__ import annotations

from typing import Any, Literal

from kohda.cloud.models import Member, User
from kohda.panel import service as panels
from kohda.panel.repository import Panel

Access = Literal["yes", "confirm", "no"]  # confirm: a member's email that nobody has vouched for yet
CLOSED = "Kohda is only for this app's own team right now. Its owner can invite you to their Kohda workspace, or open it to everyone."


async def member_for(workspace_id: str, email: str, r: Any) -> Member | None:
    email = email.strip().lower()
    return next((m for m in await r.members(workspace_id) if (m.user.email or "").strip().lower() == email), None) if email else None


async def of(panel: Panel, workspace_id: str, email: str, verified: bool, r: Any) -> Access:
    if panel.open_to_users:
        return "yes"
    if not await member_for(workspace_id, email, r):
        return "no"
    return "yes" if verified else "confirm"


async def allowed(workspace_id: str, user: User, r: Any) -> bool:
    """An app's person who is already known, on any later request."""
    panel = await panels.repo().panel(user.panel_project) if user.panel_project else None
    return bool(panel) and await of(panel, workspace_id, user.email or "", user.email_verified, r) == "yes"  # type: ignore[arg-type]


async def among(workspace_id: str, users: list[User], r: Any) -> list[User]:
    return [u for u in users if await allowed(workspace_id, u, r)]
