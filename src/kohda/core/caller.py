"""The signed-in person a request is for, as the Node backend vouched for them."""

from __future__ import annotations

from dataclasses import dataclass, field

from kohda.agent_folder.skills import agent


@dataclass(frozen=True)
class Caller:
    """The signed-in person, as the Node backend vouched for them, and the headers that act as them."""

    id: str
    name: str
    email: str
    role: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    # Where the question came from, as Node reports it: web (the Hub chat), slack_dm, slack_channel (others can read the
    # answer) or coding. Decides what knowledge and memory may be used (rag/access.py).
    channel: str = "web"
    # Languages they chose in the Hub (Settings › Profile), main one first. ("en",) = the default: no extra rule.
    languages: tuple[str, ...] = ("en",)
    # Standalone Kohda's chat panel in an onboarded app (channel "panel"): the project the panel belongs to.
    panel_project: str = ""
    # A panel user whose verified email is a workspace owner's or admin's: that member's user id and role. Coding tasks
    # asked for in the app's chat run as them (their GitHub). Empty for everyone else.
    coder: str = ""
    coder_role: str = ""
    email_verified: bool = False  # a panel user's email came from the app's server or sign-in service, not its page

    # A coding task on Kohda's own repository: GitHub is reached with KOHDA_SELF_GITHUB_TOKEN, not the person's account
    # (only coding/service.acting sets it).
    own_github: bool = False

    open_channel: bool = False  # the app allows everything in shared Slack channels (AGENT.md 'slack: channels: full')

    @property
    def guarded(self) -> bool:
        """Others read the answer, and the app wants private things kept out of it."""
        return self.channel == "slack_channel" and not self.open_channel

    @property
    def is_staff(self) -> bool:
        return self.role in agent().staff_roles

    @property
    def is_admin(self) -> bool:
        return self.role in agent().admin_roles
