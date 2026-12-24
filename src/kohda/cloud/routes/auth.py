"""Signing in to standalone Kohda.

GET /auth/providers · GET /auth/{provider}/start?next=/path · GET /auth/{provider}/callback · GET /auth/me ·
POST /auth/sign-out

start sends the browser to Google or GitHub; the callback comes back here, makes a session (cookie) and sends the
browser on to the web app (KOHDA_WEB_URL + next). A failed sign-in lands on /sign-in?error=… in the web app."""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import oauth
from kohda.cloud.models import Profile, now
from kohda.cloud.routes.views import user_view, workspace_view
from kohda.cloud.security import SESSION_COOKIE, STATE_COOKIE, Me, Repo, session_cookie
from kohda.cloud.tokens import hash_token, new_session_token, read_state, safe_next, sign_state
from kohda.core.config import settings
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.cloud.auth")
router = APIRouter(prefix="/auth", tags=["Sign-in"], route_class=TracedRoute)


def _state_path() -> str:
    """The sign-in cookie only goes to /auth/*, as the browser sees it: behind a proxy (KOHDA_PUBLIC_URL ending in /api)
    that is /api/auth."""
    return urlparse(settings().public_url).path.rstrip("/") + "/auth"


def _secure() -> bool:
    return settings().public_url.startswith("https://")


def _cookie(response: Response, name: str, value: str, seconds: int, path: str = "/") -> None:
    response.set_cookie(name, value, max_age=seconds, path=path, httponly=True, secure=_secure(), samesite="lax",
                        domain=settings().cookie_domain or None)


def _web(path: str, **query: str) -> str:
    return settings().web_url.rstrip("/") + path + (f"?{urlencode(query)}" if query else "")


def _provider(name: str) -> str:
    if name not in oauth.PROVIDERS:
        raise KohdaError(404, "not_found", "No such sign-in provider.")
    if not oauth.configured(name):
        raise KohdaError(503, "provider_off", f"Sign-in with {oauth.PROVIDERS[name].label} isn't set up.")
    return name


def dev_sign_in_on() -> bool:
    """Local development only: KOHDA_ENV=development and Kohda on localhost. Never on a deployed Kohda."""
    s = settings()
    host = urlparse(s.public_url).hostname or ""
    return s.env == "development" and host in ("localhost", "127.0.0.1")


@router.get("/providers", summary="Which sign-in buttons to show")
async def providers():
    """`{"google": bool, "github": bool, "dev": bool}`: whether each is set up on this Kohda. `dev` is local only."""
    return {**{name: oauth.configured(name) for name in oauth.PROVIDERS}, "dev": dev_sign_in_on()}


class DevSignIn(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")]
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""


@router.post("/dev/sign-in", summary="Sign in without Google or GitHub (local development only)", include_in_schema=False)
async def dev_sign_in(body: DevSignIn, request: Request, r: Repo):
    if not dev_sign_in_on():
        raise KohdaError(404, "not_found", "Not found.")
    user = await r.sign_in(Profile(provider="dev", subject=body.email.lower(), email=body.email,
                                   name=body.name or body.email.split("@")[0]))
    response = Response(status_code=204)
    await _start_session(response, user.id, request)
    log.warning("dev sign-in as %s (local development only)", user.id)
    return response


async def _start_session(response: Response, user_id: str, request: Request) -> None:
    token, token_hash = new_session_token()
    days = settings().session_days
    await request.app.state.cloud.add_session(user_id, token_hash, now() + timedelta(days=days), request.headers.get("user-agent"))
    _cookie(response, SESSION_COOKIE, token, days * 86_400)


@router.get("/{provider}/start", summary="Start signing in (a browser redirect)")
async def start(provider: str, next: str = "/"):  # noqa: A002 - the query parameter's name
    name = _provider(provider)
    nonce = secrets.token_urlsafe(16)
    state = sign_state({"p": name, "n": nonce, "next": safe_next(next)})
    response = RedirectResponse(oauth.authorize_url(name, state), status_code=302)
    _cookie(response, STATE_COOKIE, nonce, 600, path=_state_path())
    return response


@router.get("/{provider}/callback", summary="Where Google, GitHub (or dotloop, connecting only) sends the browser back")
async def callback(provider: str, request: Request, r: Repo, code: str = "", state: str = "", error: str = "",
                   nonce: Annotated[str | None, Cookie(alias=STATE_COOKIE)] = None,
                   token: Annotated[str | None, Depends(session_cookie)] = None):
    data = read_state(state) if state else None
    if provider == "slack" and data and data.get("t") == "slack_install":  # "Add to Slack" (the bot), not a person
        from kohda.slack import install

        return RedirectResponse(await install.finish(data, code, error, r), status_code=302)
    if provider in ("dotloop", "slack"):  # never a way to sign in, only an app to connect
        from kohda.cloud import connections

        if not connections.available(provider) or not (data and data.get("connect")):
            raise KohdaError(404, "not_found", "No such sign-in provider.")
        name = provider
    else:
        name = _provider(provider)
    fail = None
    if error:
        fail = "You cancelled signing in." if error == "access_denied" else "Signing in didn't work. Please try again."
    # Slack: no cookie check. Its callback may come back on another address (ngrok) than the page that started it,
    # so the signed 10-minute state alone says who it is (its start put "pt" in it: _connected checks that person).
    elif not data or data.get("p") != name or not code or (name != "slack" and (
            not nonce or not secrets.compare_digest(str(data.get("n")), nonce))):
        fail = "That sign-in link expired. Please try again."
    if not fail and data and data.get("connect"):  # connecting an account's data, not signing in
        response = await _connected(name, code, data, r, token)
        response.delete_cookie(STATE_COOKIE, path=_state_path(), domain=settings().cookie_domain or None)
        return response
    if error and data and data.get("connect"):
        back = safe_next(str(data.get("next")))
        response = RedirectResponse(_web(back, connect_error="You cancelled connecting." if error == "access_denied"
                                         else "Connecting didn't work. Please try again."), status_code=302)
        response.delete_cookie(STATE_COOKIE, path=_state_path(), domain=settings().cookie_domain or None)
        return response
    user = None
    if not fail:
        try:
            user = await r.sign_in(await oauth.profile_from_code(name, code))
        except oauth.SignInError as why:
            fail = str(why)
    if fail or not user:
        response = RedirectResponse(_web("/sign-in", error=fail or "Signing in didn't work."), status_code=302)
    else:
        log.info("signed in %s with %s", user.id, name)
        response = RedirectResponse(_web(safe_next(str(data.get("next")))), status_code=302)
        await _start_session(response, user.id, request)
    response.delete_cookie(STATE_COOKIE, path=_state_path(), domain=settings().cookie_domain or None)
    return response


async def _connected(provider: str, code: str, data: dict, r, token: str | None) -> RedirectResponse:
    """The end of connecting an account (cloud/connections.py): the same person, still signed in, in that workspace."""
    from kohda.cloud import connections

    back = safe_next(str(data.get("next")))
    ws = str(data.get("connect"))
    if data.get("pt"):  # a chat panel's popup: its start checked a Kohda-signed ticket for this person (no cookie there)
        from kohda.cloud.security import member_of

        me = await r.user(str(data.get("u")))
        try:
            allowed = bool(me) and bool(await member_of(ws, me, r, panel=True))  # type: ignore[arg-type]
        except KohdaError:
            allowed = False
    else:
        me = await r.session_user(hash_token(token)) if token else None
        allowed = bool(me) and await r.workspace(ws, me.id) is not None  # type: ignore[union-attr]
    if not me or me.id != data.get("u") or not allowed:
        return RedirectResponse(_web("/sign-in", error="Sign in again, then connect."), status_code=302)
    app = str(data.get("app") or "")  # gmail, google_calendar, google_drive or github
    if app not in connections.APPS or connections.APPS[app].oauth != provider:
        return RedirectResponse(_web(back, connect_error="That connect link isn't valid. Please try again."),
                                status_code=302)
    bot = None
    try:
        if app == "slack":  # the person's own Slack, and the bot for their Slack workspace (one "Allow")
            account, scopes, tokens, bot = await connections.slack_exchange(code)
        else:
            account, scopes, tokens = await connections.exchange(app, code)
    except connections.ConnectError as why:
        return RedirectResponse(_web(back, connect_error=str(why)), status_code=302)
    await r.save_connection(ws, me.id, app, account, scopes, tokens, settings().token_key)
    log.info("connected %s for %s in %s", app, me.id, ws)
    extra = {}
    if app == "slack":
        from kohda.slack import install

        extra["slack_bot"] = await install.adopt(bot, ws, me.id, r)
    return RedirectResponse(_web(back, connected=app, **extra), status_code=302)


@router.get("/me", summary="The signed-in person and their workspaces")
async def me(me: Me, r: Repo):
    if me.panel_project:  # an app's panel user: only the workspace their panel's project is in, as "panel"
        from kohda.cloud.security import member_of
        from kohda.projects import service as projects

        project = await projects.repo().project_by_id(me.panel_project) if projects.repo() else None  # type: ignore[union-attr]
        spaces = [await member_of(project.workspace_id, me, r, panel=True)] if project else []
        return {"user": {**user_view(me), "panel": {"projectId": me.panel_project, "role": me.app_role}},
                "workspaces": [workspace_view(w) for w in spaces]}
    return {"user": user_view(me), "workspaces": [workspace_view(w) for w in await r.workspaces(me.id)]}


@router.post("/sign-out", summary="Sign out (ends this session)")
async def sign_out(r: Repo, token: Annotated[str | None, Depends(session_cookie)] = None):
    if token:
        await r.end_session(hash_token(token))
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/", domain=settings().cookie_domain or None)
    return response
