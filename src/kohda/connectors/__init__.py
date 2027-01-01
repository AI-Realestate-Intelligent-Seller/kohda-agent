"""Kohda's tools for a person's connected apps (standalone Kohda, Phase 2): Gmail, Google Calendar, Google Drive, Outlook
Mail, Outlook Calendar, OneDrive (each connected on its own), GitHub, Lofty, dotloop, Follow Up Boss and Lob. Reads run at once, as the person. Changes (a calendar event, an email
draft, a mailed postcard…) wait for Confirm, like every change. A person without a connection gets connect_account, which puts a Connect button under the
reply.

The tools on offer depend on what this person connected, so graph/builder.py asks tools_for() per question."""

from __future__ import annotations

from typing import Any

from kohda.cloud.connections import LOB_TEST_ONLY
from kohda.connectors import (
    dotloop,
    followupboss,
    github,
    google,
    lob,
    lofty,
    microsoft,
    sequences,
    slack,
)
from kohda.connectors.http import ToolError

ACTION = "kohda:connector"  # the Proposal path of a confirmed change (graph/builder.py runs it with run_action)

CONNECT_TOOL = {
    "name": "connect_account",
    "description": "Put a Connect button under your reply so the person can link one app to Kohda: gmail, "
    "google_calendar, google_drive, outlook_mail, outlook_calendar, onedrive (Microsoft's Outlook email, Outlook calendar "
    "and OneDrive files, personal or work accounts; each app is connected on its own), github (repositories and issues), followupboss "
    "(Follow Up Boss CRM, with their API key), lofty (Lofty CRM, with their API key), lob (Lob, to mail "
    "postcards and letters from their own account, with their API keys), dotloop (loops and contacts) "
    "or slack (search, read and post in their Slack as them). Use it when they ask for something in an app that isn't connected yet, or ask to connect one, or to add "
    "another Google or Microsoft account (Gmail, Calendar, Drive, Outlook Mail, Outlook Calendar and OneDrive can each "
    "have several; they pick the account on Google's or Microsoft's screen); call it once per app needed. After they connect, they ask again. connectMLS, ShowingTime, reZEN, Zenlist, Giraffe360, "
    "Canva, Crexi and CoStar can't be connected yet: say so.",
    "input_schema": {
        "type": "object",
        "properties": {"provider": {"type": "string", "enum": ["gmail", "google_calendar", "google_drive", "outlook_mail",
                                                                "outlook_calendar", "onedrive", "github", "followupboss",
                                                                "lofty", "lob", "dotloop", "slack"]}},
        "required": ["provider"],
    },
}

# app → its tools (Google's and Microsoft's split per app in their APP_OF; those apps can have several accounts)
_SPLIT = (google, microsoft, sequences)
_OTHER = {"github": github, "followupboss": followupboss, "lofty": lofty, "lob": lob, "dotloop": dotloop,
          "slack": slack}
READS = {**google.READS, **microsoft.READS, **sequences.READS, **github.READS, **followupboss.READS, **lofty.READS, **lob.READS, **dotloop.READS, **slack.READS}  # tool name → async (caller, args) → text
CHANGES = {**google.CHANGES, **microsoft.CHANGES, **sequences.CHANGES, **github.CHANGES, **followupboss.CHANGES, **lofty.CHANGES, **lob.CHANGES, **dotloop.CHANGES, **slack.CHANGES}  # tool name → (Confirm card label, async (caller, args) → (ok, text), check(args) → error)


Accounts = dict[str, tuple[str, ...]]  # app → its connected accounts, the default first (cloud/connections.connected)


def _with_accounts(tool: dict[str, Any], accounts: tuple[str, ...]) -> dict[str, Any]:
    """A Google or Microsoft tool when the person connected several accounts of that app: which one to use."""
    if len(accounts) < 2 or tool["name"] in sequences.ANY_ACCOUNT:
        return tool
    schema = tool["input_schema"]
    which = ("Which connected account. If the chat doesn't make it clear, leave it out: the card shows the default. A "
             "reply in a thread goes from the account the thread is in." if tool["name"] in CHANGES else
             "Which connected account to look in. An id only works with the account it was found in. If they don't say "
             "which, look in each of them (one call per account), and say which account you found things in.")
    return {**tool, "input_schema": {**schema, "properties": {
        **schema["properties"],
        "account": {"type": "string", "enum": list(accounts), "description": f"{which} Default: {accounts[0]}"}}}}


def choose(tool: str, args: dict[str, Any], accounts: Accounts) -> tuple[dict[str, Any], str | None]:
    """The arguments with the account settled (a change is tied to it before Confirm), or what's wrong."""
    if tool in sequences.ANY_ACCOUNT:
        return args, None
    app = provider_of(tool)
    mine = accounts.get(app or "", ())
    if tool == "lob_mail" and mine and mine[0].startswith(LOB_TEST_ONLY):  # said before there is a card to Confirm
        return args, lob.NO_LIVE
    if not any(app in module.APP_OF.values() for module in _SPLIT) or not mine:
        return args, None
    wanted = str(args.get("account") or "").strip().lower()
    found = next((a for a in mine if a.lower() == wanted), None) if wanted else mine[0]
    if found is None:
        return args, f"{wanted} isn't connected. Connected here: {', '.join(mine)}. (connect_account adds another.)"
    return ({**args, "account": found} if found else args), None  # (one saved long ago may have no name)


async def read(caller: Any, tool: str, args: dict[str, Any], accounts: Accounts) -> str:
    """Look something up at once. With several accounts, the answer starts with the one it came from."""
    args, problem = choose(tool, args, accounts)
    if problem:
        raise ToolError(problem)
    found = await READS[tool](caller, args)
    return f"In {args['account']}:\n{found}" if args.get("account") and len(accounts.get(provider_of(tool) or "", ())) > 1 else found


def tools_for(connected: Accounts, can_connect: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [_with_accounts(t, connected[app]) for module in _SPLIT
                                 for app in dict.fromkeys(module.APP_OF.values()) if app in connected
                                 for t in module.tools_for(app)]
    for app, module in _OTHER.items():
        if app in connected:
            out += module.TOOLS
    if can_connect:
        out.append(CONNECT_TOOL)
    return out


def provider_of(tool: str) -> str | None:
    for module in _SPLIT:
        if tool in module.APP_OF:
            return module.APP_OF[tool]
    for app, module in _OTHER.items():
        if tool in module.READS or tool in getattr(module, "CHANGES", {}):
            return app
    return None


async def run_action(caller: Any, body: dict) -> tuple[bool, str]:
    """A confirmed change: body = {"tool": name, "args": {...}, "call": this one change's id, so Lob never
    mails it twice and follow-up emails never start twice}."""
    found = CHANGES.get(str(body.get("tool")))
    if not found:
        return False, "Unknown change."
    args = body.get("args") or {}
    return await found[1](caller, {**args, "call": body.get("call")} if body["tool"] in ("lob_mail", "sequence_start") else args)
