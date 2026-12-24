"""Slack, as the person (their own Slack connection, a user token): search and read the channels and DMs they can see,
and post a message as them after Confirm. The bot (kohda/slack/) is a separate thing: this is the person's own access."""

from __future__ import annotations

import re
from typing import Any

from kohda.connectors.http import ToolError, call, text

API = "https://slack.com/api"
READ_METHODS = {
    "conversations.list": "the channels and DMs they're in (types=public_channel,private_channel,im,mpim)",
    "conversations.history": "a channel's recent messages (channel, limit, oldest, latest)",
    "conversations.replies": "a thread (channel, ts)",
    "conversations.info": "one channel (channel)",
    "users.info": "one person (user)",
    "users.list": "the people in the workspace (limit)",
}
RECONNECT = {"invalid_auth", "token_revoked", "token_expired", "account_inactive", "not_authed"}
CHANNEL = re.compile(r"^[CGD][A-Z0-9]{6,20}$")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "slack_search",
        "description": "Search the person's Slack (as them: only what they can see), like Slack's search box. Supports "
        "Slack's modifiers: in:#channel, from:@name, before:2026-12-01, after:…, has:link. Returns matching messages with "
        "their channel, who wrote them, when, and a link.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}, "count": {"type": "integer", "minimum": 1, "maximum": 50}}, "required": ["query"]},
    },
    {
        "name": "slack_get",
        "description": "Read from the person's Slack (as them, read-only). method is one of: "
        + "; ".join(f"{m}: {what}" for m, what in READ_METHODS.items()) + ". params are that method's arguments.",
        "input_schema": {"type": "object", "properties": {
            "method": {"type": "string", "enum": list(READ_METHODS)},
            "params": {"type": "object", "additionalProperties": {"type": ["string", "integer", "boolean"]}}},
            "required": ["method"]},
    },
    {
        "name": "slack_post",
        "description": "Post a message in Slack as the person (waits for their Confirm). channel: a channel id (C…, G…) "
        "or DM id (D…) from slack_get/slack_search. thread_ts: reply in that thread. Write in Slack's format.",
        "input_schema": {"type": "object", "properties": {
            "channel": {"type": "string"}, "text": {"type": "string"}, "thread_ts": {"type": "string"},
            "channel_name": {"type": "string", "description": "The channel or person's name, shown on the Confirm card"},
            "summary": {"type": "string", "description": "What will happen, in one sentence."}},
            "required": ["channel", "text", "summary"]},
    },
]


async def _slack(caller: Any, method: str, params: dict[str, Any], *, post: bool = False) -> dict:
    if post:
        res = await call(caller, "slack", "POST", f"{API}/{method}", json=params)
    else:
        res = await call(caller, "slack", "POST", f"{API}/{method}", data={k: str(v) for k, v in params.items()})
    body = res.json() if res.status_code == 200 else {"ok": False, "error": f"http_{res.status_code}"}
    if not body.get("ok"):
        error = str(body.get("error") or "unknown")
        if error in RECONNECT:
            raise ToolError("Slack no longer accepts this connection. Ask the person to connect Slack again (connect_account).")
        if error == "missing_scope":
            raise ToolError("The Slack connection doesn't allow this. Ask the person to connect Slack again (connect_account).")
        if error == "ratelimited":
            raise ToolError("Slack says too many requests right now. Wait a minute, then try again with fewer calls.")
        raise ToolError(f"Slack said: {error}.")
    return body


def _message(m: dict) -> dict:
    channel = m.get("channel") if isinstance(m.get("channel"), dict) else {}
    return {k: v for k, v in {"text": m.get("text"), "user": m.get("username") or m.get("user"), "ts": m.get("ts"),
                              "thread_ts": m.get("thread_ts"), "replies": m.get("reply_count"),
                              "channel": channel.get("name"), "channel_id": channel.get("id"),
                              "link": m.get("permalink")}.items() if v}


async def slack_search(caller: Any, args: dict) -> str:
    query = " ".join(str(args.get("query") or "").split())
    if not query:
        raise ToolError("Give words to search for.")
    count = max(1, min(int(args.get("count") or 20), 50))
    body = await _slack(caller, "search.messages", {"query": query, "count": count, "sort": "timestamp"})
    found = body.get("messages") or {}
    return text({"total": found.get("total", 0), "messages": [_message(m) for m in found.get("matches") or []]})


def _slim(method: str, body: dict) -> Any:
    if method == "conversations.list":
        return [{"id": c.get("id"), "name": c.get("name") or c.get("user"), "private": c.get("is_private"),
                 "dm": c.get("is_im"), "members": c.get("num_members")} for c in body.get("channels") or []]
    if method in ("conversations.history", "conversations.replies"):
        return {"messages": [_message(m) for m in body.get("messages") or []], "more": body.get("has_more", False)}
    if method == "users.list":
        return [{"id": u.get("id"), "name": u.get("real_name") or u.get("name"), "title": (u.get("profile") or {}).get("title")}
                for u in body.get("members") or [] if not u.get("deleted") and not u.get("is_bot")]
    if method == "users.info":
        u = body.get("user") or {}
        p = u.get("profile") or {}
        return {"id": u.get("id"), "name": u.get("real_name") or u.get("name"), "title": p.get("title"),
                "email": p.get("email"), "timezone": u.get("tz")}
    return {k: v for k, v in body.items() if k not in ("ok", "response_metadata")}


async def slack_get(caller: Any, args: dict) -> str:
    method = str(args.get("method") or "")
    if method not in READ_METHODS:
        raise ToolError(f"method must be one of: {', '.join(READ_METHODS)}.")
    params = {k: v for k, v in (args.get("params") or {}).items() if isinstance(v, str | int | bool)}
    if method in ("conversations.list", "users.list", "conversations.history"):
        params.setdefault("limit", 100 if method == "conversations.history" else 200)
    if method == "conversations.list":
        params.setdefault("types", "public_channel,private_channel,im,mpim")
        params.setdefault("exclude_archived", "true")
    return text(_slim(method, await _slack(caller, method, params)))


def _check_post(args: dict) -> str | None:
    if not CHANNEL.match(str(args.get("channel") or "")):
        return "channel must be a Slack channel or DM id (C…, G… or D…). Find it with slack_get conversations.list."
    if not str(args.get("text") or "").strip():
        return "Write the message."
    if len(str(args["text"])) > 4000:
        return "Keep the message under 4000 characters."
    return None


async def slack_post(caller: Any, args: dict) -> tuple[bool, str]:
    body = {"channel": args["channel"], "text": str(args["text"]), "unfurl_links": False}
    if args.get("thread_ts"):
        body["thread_ts"] = str(args["thread_ts"])
    try:
        sent = await _slack(caller, "chat.postMessage", body, post=True)
    except ToolError as e:
        return False, str(e)
    where = args.get("channel_name") or args["channel"]
    return True, f"Posted in {where} as you (message ts {sent.get('ts', '?')})."


READS = {"slack_search": slack_search, "slack_get": slack_get}
CHANGES = {"slack_post": ("Post a message in Slack", slack_post, _check_post)}
