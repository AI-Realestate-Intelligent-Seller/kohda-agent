"""An app's own server, for a chat with no open page of the app around it (Slack).

In the panel, the app's page makes Kohda's calls with the person's session (panel/service.py). Someone writing in Slack
has no page open, so Kohda asks the app's server instead (AGENT.md 'api: server:'), signing each request with the app's
secret:

  POST {server}/people   {"emails": […]}               → {"people": [{id, email, name, role}]}   those who may use Kohda
  POST {server}/session  {"email", "channel", "team"}  → {"headers": {…}, "id"}   a short sign-in of theirs, for one answer
  POST {server}/end      {"id"}                         ends it

With 'slack: handoff: true', the app does some of the work in Slack itself (SpaceMatch's Coding desk threads), as this bot
(cloud/routes/apps.py slack call):
  POST {server}/slack-event   {"team", "event"}         → {"taken": bool}   a new message; not taken = Kohda answers it
  POST {server}/slack-action  {"team", "payload"}       → {"taken": bool}   a click on one of the app's buttons (coding_…)

Then the calls go to the app's API with those headers: every rule of the app still applies, as that person. The headers
stay in memory, on the Caller, until the answer is done.

Signature: X-Kohda-Signature = hex HMAC-SHA256(secret, "kohda-app:<timestamp>:<people|session|…>:<body>")."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from kohda.agent_folder.skills import Folder
from kohda.cloud.models import User
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.panel import service as panels
from kohda.projects import app_pack
from kohda.projects import service as projects
from kohda.projects.models import Project
from kohda.storage.uploads import uploads

log = logging.getLogger("kohda.panel")
FILE_ID = re.compile(r"^up:[\w-]{10,40}$")
MAX_FILE = 20 * 1024 * 1024
MAX_ANSWER = 400_000  # characters, as the page sends at most

_http: httpx.AsyncClient | None = None
_moved: dict[tuple[str, str], str] = {}  # (person, Kohda's file id) → the app's id for it


def new_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """Its own client, which never keeps a cookie: one person's sign-in must not reach another's call."""
    return httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0), follow_redirects=False, transport=transport,
                             cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])))


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = new_client()
    return _http


def use_http(client: httpx.AsyncClient | None) -> None:
    global _http
    _http = client


def sign(secret: str, timestamp: str, what: str, body: bytes) -> str:
    return hmac.new(secret.encode(), f"kohda-app:{timestamp}:{what}:".encode() + body, hashlib.sha256).hexdigest()


async def _app(project_id: str) -> tuple[Project, Folder, str]:
    """The project, its approved files and its secret; an error in the person's words when it can't be used."""
    pr = projects.repo()
    project = await pr.project_by_id(project_id) if pr else None
    panel = await panels.repo().panel(project_id) if project else None
    folder = await app_pack.folder(pr, project) if pr and project else None
    secret = await panels.repo().secret(project_id) if panel else None
    if not project or not panel or not panel.enabled or not folder or not folder.agent.server or not secret:
        raise KohdaError(409, "app_not_ready", f"{project.name if project else 'The app'} isn't ready for Slack yet. An admin has to approve "
                         "what Kohda may do there first.")
    return project, folder, secret


async def ready(project_id: str) -> bool:
    try:
        await _app(project_id)
    except KohdaError:
        return False
    return True


async def _ask(app: tuple[Project, Folder, str], what: str, body: dict, seconds: float = 20.0) -> dict:
    project, folder, secret = app
    raw, ts = json.dumps(body).encode(), str(int(time.time()))
    try:
        res = await http().post(f"{project.app_url}{folder.agent.api_prefix}{folder.agent.server}/{what}", content=raw, timeout=seconds, headers={
            "Content-Type": "application/json", "Accept": "application/json", "X-Kohda-Timestamp": ts,
            "X-Kohda-Signature": sign(secret, ts, what, raw)})
        data = res.json() if res.status_code == 200 else None
    except (httpx.HTTPError, ValueError) as e:
        log.warning("app server %s: %s failed: %s", project.id, what, e.__class__.__name__)
        data = None
    else:
        if data is None:
            log.warning("app server %s: %s answered %s", project.id, what, res.status_code)
    if not isinstance(data, dict):
        raise KohdaError(502, "app_unreachable", f"I can't reach {folder.agent.app} right now. Try again in a minute.")
    return data


async def hand(project_id: str, what: str, body: dict) -> bool:
    """Offers the app a Slack message or click. True when it took it. It works before it answers, so it gets time."""
    app = await _app(project_id)
    return app[1].agent.handoff and (await _ask(app, what, body, 280.0)).get("taken") is True


async def people(project_id: str, emails: list[str]) -> list[User]:
    """Those of these email addresses who may use Kohda in the app, as its chat users (the same as in the panel)."""
    asked = sorted({e.strip().lower() for e in emails if e.strip()})
    if not asked:
        return []
    found = (await _ask(await _app(project_id), "people", {"emails": asked})).get("people")
    out = []
    for p in found if isinstance(found, list) else []:
        email = str(p.get("email") or "").strip().lower()
        if email in asked and p.get("id"):
            out.append(await panels.repo().app_user(project_id, str(p["id"])[:200], email, str(p.get("name") or email)[:200],
                                                    str(p.get("role") or "")[:60], True))
    return out


@asynccontextmanager
async def acting(caller: Caller, team_id: str | None) -> AsyncIterator[Caller]:
    """The caller with a short sign-in of theirs in the app, ended afterwards. Anyone but an app's user: as they are."""
    if not caller.panel_project or caller.channel == "panel":
        yield caller
        return
    app = await _app(caller.panel_project)
    got = await _ask(app, "session", {"email": caller.email, "channel": caller.channel, "team": team_id or ""})
    allowed = {h.lower() for h in app[1].agent.forward_headers}
    headers = {str(k).lower(): str(v) for k, v in (got.get("headers") or {}).items() if str(k).lower() in allowed}
    try:
        yield replace(caller, headers=headers, open_channel=app[1].agent.open_channels)
    finally:
        try:
            await _ask(app, "end", {"id": str(got.get("id") or "")})
        except KohdaError:
            pass  # it runs out by itself


async def address(project_id: str) -> str:
    pr = projects.repo()
    project = await pr.project_by_id(project_id) if pr else None
    return project.app_url if project else ""


# ---------------------------------------------------------------- calls


async def run(caller: Caller, call: dict) -> dict:
    """One call Kohda proposed, made as the person: {"status", "body"} or {"status": 0, "error"}, as the page answers."""
    try:
        project, folder, _ = await _app(caller.panel_project)
        base, method, body = project.app_url + folder.agent.api_prefix, str(call["method"]), call.get("body")
        if body is not None and folder.agent.uploads:
            body = await _with_app_ids(caller, base + folder.agent.uploads, body)
    except (KohdaError, httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as e:
        why = e.message if isinstance(e, KohdaError) else "An attached file couldn't be sent to the app."
        return {"status": 0, "error": f"Nothing was changed. {why}"}
    try:
        res = await http().request(method, base + str(call["path"]), headers={**caller.headers, "accept": "application/json"},
                                   **({"json": body} if body is not None and method != "GET" else {}))
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return {"status": 0, "error": "The app couldn't be reached. Nothing was changed."}
    except httpx.HTTPError as e:
        log.warning("app call %s %s: %s", method, str(call["path"]).split("?")[0], e.__class__.__name__)
        return {"status": 504, "body": "The app didn't answer in time. A change may still have happened: look it up before trying again."}
    return {"status": res.status_code, "body": res.text[:MAX_ANSWER]}


async def _with_app_ids(caller: Caller, url: str, value: Any) -> Any:
    """The body with Kohda's own files ("up:…") put in the app first, and the app's ids in their place."""
    if isinstance(value, str):
        return await _move(caller, url, value) if FILE_ID.match(value) else value
    if isinstance(value, list):
        return [await _with_app_ids(caller, url, v) for v in value]
    if isinstance(value, dict):
        return {k: await _with_app_ids(caller, url, v) for k, v in value.items()}
    return value


async def _move(caller: Caller, url: str, file_id: str) -> str:
    key = (caller.id, file_id)
    if key in _moved:
        return _moved[key]
    found = await uploads().read(caller, file_id, "document", MAX_FILE)
    if not found:
        return file_id  # not Kohda's: it's the app's own already
    data, mime = found
    name = await _name(caller, file_id)
    begun = await _json(caller, url, {"name": name[:180], "size": len(data), "mimeType": mime})
    size = int(begun["chunkSize"])
    for i, to in enumerate(begun["urls"]):
        at = urlsplit(str(to))
        if at.scheme != "https" and at.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("The app gave an address that isn't https.")
        put = await http().put(str(to), content=data[i * size:(i + 1) * size], headers={"content-type": "application/octet-stream"})
        put.raise_for_status()
    kept = await _json(caller, f"{url}/{quote(str(begun['id']), safe='')}/complete", None)
    while len(_moved) >= 2000:
        _moved.pop(next(iter(_moved)))
    _moved[key] = str(kept["id"])
    return _moved[key]


async def _name(caller: Caller, file_id: str) -> str:
    named = getattr(uploads(), "name", None)
    return (await named(caller, file_id) if named else None) or "file"


async def _json(caller: Caller, url: str, body: dict | None) -> dict:
    res = await http().post(url, headers={**caller.headers, "accept": "application/json"}, **({"json": body} if body is not None else {}))
    res.raise_for_status()
    return res.json()


async def file(caller: Caller, file_id: str) -> bytes | None:
    """One of the person's files in the app (a picture it made), to post in Slack."""
    _, folder, _ = app = await _app(caller.panel_project)
    if not folder.agent.uploads or not FILE_ID.match(file_id):
        return None
    try:
        async with http().stream("GET", f"{app[0].app_url}{folder.agent.api_prefix}{folder.agent.uploads}/{file_id.removeprefix('up:')}/download",
                                 headers=caller.headers) as res:
            if res.status_code != 200:
                return None
            data = b""
            async for piece in res.aiter_bytes():
                data += piece
                if len(data) > MAX_FILE:
                    return None
            return data
    except httpx.HTTPError:
        return None
