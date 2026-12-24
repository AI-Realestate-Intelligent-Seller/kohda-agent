"""Kohda's tools for a person's connected apps (standalone Kohda, Phase 2): Gmail, Google Calendar, Google Drive (each
connected on its own), GitHub, Lofty and dotloop (read-only) and Follow Up Boss. Reads run at once, as the person. The two changes (a calendar event, an email draft) wait for
Confirm, like every change. A person without a connection gets connect_account, which puts a Connect button under the
reply.

The tools on offer depend on what this person connected, so graph/builder.py asks tools_for() per question."""

from __future__ import annotations

from typing import Any

from kohda.connectors import dotloop, followupboss, github, google, lofty, slack

ACTION = "kohda:connector"  # the Proposal path of a confirmed change (graph/builder.py runs it with run_action)

CONNECT_TOOL = {
    "name": "connect_account",
    "description": "Put a Connect button under your reply so the person can link one app to Kohda: gmail, "
    "google_calendar, google_drive (each is connected on its own), github (repositories, read-only), followupboss "
    "(Follow Up Boss CRM, with their API key), lofty (Lofty CRM, read-only, with their API key) or dotloop (loops, "
    "read-only) or slack (search, read and post in their Slack as them). Use it when they ask for something in an app that isn't connected yet, or ask to connect one; call "
    "it once per app needed. After they connect, they ask again. connectMLS, ShowingTime, reZEN, Zenlist, Giraffe360, "
    "Canva, Crexi and CoStar can't be connected yet: say so.",
    "input_schema": {
        "type": "object",
        "properties": {"provider": {"type": "string", "enum": ["gmail", "google_calendar", "google_drive", "github",
                                                                "followupboss", "lofty", "dotloop", "slack"]}},
        "required": ["provider"],
    },
}

# app → its tools (Google's split per app in google.APP_OF)
_OTHER = {"github": github, "followupboss": followupboss, "lofty": lofty, "dotloop": dotloop, "slack": slack}
READS = {**google.READS, **github.READS, **followupboss.READS, **lofty.READS, **dotloop.READS, **slack.READS}  # tool name → async (caller, args) → text
CHANGES = {**google.CHANGES, **followupboss.CHANGES, **slack.CHANGES}  # tool name → (Confirm card label, async (caller, args) → (ok, text), check(args) → error)


def tools_for(connected: set[str], can_connect: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [t for app in ("gmail", "google_calendar", "google_drive") if app in connected
                                 for t in google.tools_for(app)]
    for app, module in _OTHER.items():
        if app in connected:
            out += module.TOOLS
    if can_connect:
        out.append(CONNECT_TOOL)
    return out


def provider_of(tool: str) -> str | None:
    if tool in google.APP_OF:
        return google.APP_OF[tool]
    for app, module in _OTHER.items():
        if tool in module.READS or tool in getattr(module, "CHANGES", {}):
            return app
    return None


async def run_action(caller: Any, body: dict) -> tuple[bool, str]:
    """A confirmed change: body = {"tool": name, "args": {...}}."""
    found = CHANGES.get(str(body.get("tool")))
    if not found:
        return False, "Unknown change."
    return await found[1](caller, body.get("args") or {})
