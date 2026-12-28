"""Slack's Web API with one token (a workspace's bot token, or a person's own), and Slack's request signing.

Every Slack call answers HTTP 200 with {"ok": false, "error": …} when it didn't work: callers check "ok"."""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Any

import httpx

from kohda.connectors.http import http

log = logging.getLogger("kohda.slack")

API = "https://slack.com/api"
FIVE_MINUTES = 5 * 60


def valid_signature(secret: str, raw: bytes, timestamp: str | None, signature: str | None, now: float | None = None) -> bool:
    """v0=HMAC-SHA256(signing secret, "v0:<timestamp>:<raw body>"), at most 5 minutes old (no replays)."""
    if not secret or not timestamp or not signature or not timestamp.isdigit():
        return False
    if abs(int(now if now is not None else time.time()) - int(timestamp)) > FIVE_MINUTES:
        return False
    want = "v0=" + hmac.new(secret.encode(), b"v0:" + timestamp.encode() + b":" + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, signature)


def why_refused(secret: str, timestamp: str | None, signature: str | None) -> str:
    """For the log: the likely reason a request's signature didn't check out."""
    if not signature:
        return "no signature (not from Slack?)"
    if timestamp and timestamp.isdigit() and abs(time.time() - int(timestamp)) > FIVE_MINUTES:
        return "timestamp more than 5 minutes off (check this computer's clock)"
    if len(secret) != 32 or any(c not in "0123456789abcdef" for c in secret):
        return "KOHDA_SLACK_SIGNING_SECRET doesn't look like a Signing Secret (32 characters 0-9 a-f)"
    return "signature doesn't match: the signing secret is from another Slack app, or was regenerated"


class Slack:
    """The Web API calls Kohda needs, as one token."""

    def __init__(self, token: str | None):
        self.token = token

    async def call(self, method: str, body: dict[str, Any] | None = None, *, form: bool = False) -> dict[str, Any]:
        if not self.token:
            return {"ok": False, "error": "not_configured"}
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            if form:
                res = await http().post(f"{API}/{method}", headers=headers, data={k: str(v) for k, v in (body or {}).items()},
                                        timeout=10.0)
            else:
                res = await http().post(f"{API}/{method}", headers={**headers, "Content-Type": "application/json; charset=utf-8"},
                                        json=body or {}, timeout=10.0)
        except httpx.HTTPError as e:
            log.warning("slack %s unreachable: %s", method, e.__class__.__name__)
            return {"ok": False, "error": "unreachable"}
        try:
            data = res.json()
        except ValueError:
            data = {"ok": False, "error": f"http_{res.status_code}"}
        if not data.get("ok"):
            log.warning("slack %s failed: %s", method, data.get("error"))
        return data

    async def post(self, channel: str, thread_ts: str | None, text: str, blocks: list[dict] | None = None) -> str | None:
        """A message (in a thread when thread_ts is given); its ts, or None."""
        body: dict[str, Any] = {"channel": channel, "text": text[:3000], "unfurl_links": False}
        if thread_ts:
            body["thread_ts"] = thread_ts
        if blocks:
            body["blocks"] = blocks
        r = await self.call("chat.postMessage", body)
        return r.get("ts") if r.get("ok") else None

    async def update(self, channel: str, ts: str, text: str, blocks: list[dict] | None = None) -> bool:
        return bool((await self.call("chat.update", {"channel": channel, "ts": ts, "text": text[:3000], "blocks": blocks or []})).get("ok"))

    async def delete(self, channel: str, ts: str) -> None:
        await self.call("chat.delete", {"channel": channel, "ts": ts})

    async def whisper(self, channel: str, thread_ts: str | None, user: str, text: str) -> None:
        """A line only this person sees (posted normally if Slack won't)."""
        body = {"channel": channel, "user": user, "text": text[:3000], **({"thread_ts": thread_ts} if thread_ts else {})}
        if not (await self.call("chat.postEphemeral", body)).get("ok"):
            await self.post(channel, thread_ts, text)

    async def open_view(self, trigger_id: str, view: dict) -> bool:
        """A popup form. Slack allows it only within 3 seconds of the person's click."""
        return bool((await self.call("views.open", {"trigger_id": trigger_id, "view": view})).get("ok"))

    async def publish_home(self, user: str, blocks: list[dict]) -> bool:
        return bool((await self.call("views.publish", {"user_id": user, "view": {"type": "home", "blocks": blocks[:100]}})).get("ok"))

    async def replies(self, channel: str, thread_ts: str, before: str, pages: int = 5) -> list[dict]:
        """A thread's messages up to `before`, oldest first. What Slack gave, when it stops answering halfway (it limits
        this call hard for apps it hasn't reviewed that are shared with other workspaces)."""
        out: list[dict] = []
        cursor = ""
        for _ in range(pages):
            page = await self.call("conversations.replies", {"channel": channel, "ts": thread_ts, "latest": before, "limit": 200,
                                                             **({"cursor": cursor} if cursor else {})}, form=True)
            if not page.get("ok"):
                break
            out += page.get("messages") or []
            cursor = (page.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
        return out

    async def name_of(self, user: str) -> str:
        r = await self.call("users.info", {"user": user}, form=True)
        found = r.get("user") or {}
        profile = found.get("profile") or {}
        return str(profile.get("display_name") or profile.get("real_name") or found.get("real_name") or found.get("name") or "Someone")

    async def react(self, channel: str, ts: str, name: str, remove: bool = False) -> None:
        await self.call("reactions.remove" if remove else "reactions.add", {"channel": channel, "timestamp": ts, "name": name})

    async def email_of(self, user: str) -> str | None:
        r = await self.call("users.info", {"user": user}, form=True)
        found = r.get("user") or {}
        if not r.get("ok") or found.get("is_bot") or found.get("deleted"):
            return None
        email = (found.get("profile") or {}).get("email")
        return email.strip().lower() if email else None

    async def open_dm(self, user: str) -> str | None:
        r = await self.call("conversations.open", {"users": user})
        return (r.get("channel") or {}).get("id") if r.get("ok") else None

    async def members(self, limit: int = 2000) -> list[dict]:
        out: list[dict] = []
        cursor = ""
        while len(out) < limit:
            page = await self.call("users.list", {"limit": 200, **({"cursor": cursor} if cursor else {})}, form=True)
            if not page.get("ok"):
                break
            out += page.get("members") or []
            cursor = (page.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
        return out

    async def upload(self, channel: str, thread_ts: str, name: str, data: bytes) -> bool:
        """A file into a thread: an upload address, the bytes, then share it (needs files:write)."""
        slot = await self.call("files.getUploadURLExternal", {"filename": name, "length": len(data)}, form=True)
        if not slot.get("ok") or not slot.get("upload_url"):
            return False
        try:
            sent = await http().post(slot["upload_url"], content=data, timeout=30.0)
        except httpx.HTTPError:
            return False
        if sent.status_code >= 300:
            return False
        done = await self.call("files.completeUploadExternal", {"files": [{"id": slot["file_id"], "title": name}],
                                                                "channel_id": channel, "thread_ts": thread_ts})
        return bool(done.get("ok"))

    async def download(self, file: dict, max_bytes: int) -> bytes | None:
        """A file someone posted (needs files:read). Only Slack's own file host."""
        url = file.get("url_private_download") or file.get("url_private") or ""
        if not self.token or not url.startswith("https://files.slack.com/") or (file.get("size") or 0) > max_bytes:
            return None
        try:
            res = await http().get(url, headers={"Authorization": f"Bearer {self.token}"}, timeout=20.0,
                                    follow_redirects=True)
        except httpx.HTTPError:
            return None
        if res.status_code != 200 or "text/html" in res.headers.get("content-type", "") or len(res.content) > max_bytes:
            return None
        return res.content


async def respond(url: str, text: str, blocks: list[dict] | None = None) -> None:
    """The answer to a slash command, only for the person who typed it."""
    if not url.startswith("https://hooks.slack.com/"):
        return
    try:
        await http().post(url, json={"response_type": "ephemeral", "text": text, **({"blocks": blocks} if blocks else {})}, timeout=10.0)
    except httpx.HTTPError as e:
        log.warning("slack: couldn't answer a command: %s", e.__class__.__name__)
