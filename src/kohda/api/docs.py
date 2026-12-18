"""Swagger UI for Kohda, behind a sign-in. On only with KOHDA_DOCS=true.

  GET  /docs           the API reference (admins only; otherwise → /docs/login)
  GET  /openapi.json   the schema it reads (admins only)
  GET  /docs/login     email + password form       POST /docs/login   POST /docs/logout

Signing in checks the person with the app itself: Kohda signs in to the Node backend with the email and password
(KOHDA_DOCS_SIGN_IN_PATH), reads the session (KOHDA_DOCS_SESSION_PATH), signs that session out again, and lets the
person in only if their role is one of AGENT.md's admin roles. Kohda then keeps its own signed cookie for
DOCS_HOURS. Nothing here lets a browser call Kohda's other routes: those still need the service key and caller headers
(the Authorize button in the page).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import time
from urllib.parse import parse_qs

import httpx
from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from kohda.agent_folder.skills import agent
from kohda.core.config import settings
from kohda.hub import client as hub_api

log = logging.getLogger("kohda.docs")
COOKIE = "kohda_docs"
DOCS_HOURS = 8

# Shown in Swagger in this order, folded until opened.
TAGS = [
    {"name": "System", "description": "Liveness."},
    {"name": "Chat", "description": "Ask Kohda and read the person's daily allowance. RAG, when on, works inside /ask (see the top of this page)."},
    {"name": "Threads", "description": "The person's own conversations, and confirming or cancelling a proposed change."},
    {"name": "Admin", "description": "Kohda's action log, usage and settings (admins)."},
    {"name": "RAG · Memories", "description": "What Kohda remembers about the person (their own notes only). 503 rag_off when RAG is off."},
    {"name": "RAG · Feedback", "description": "Thumbs up / down on an answer. 503 rag_off when RAG is off."},
    {"name": "RAG · Integrations", "description": "Called by the Node backend, not by a page: code hints for the Coding desk, and Hub "
                                              "change events that queue a re-sync."},
    {"name": "RAG · Knowledge admin", "description": "The admin panel's Knowledge page (admins): index status, sources and syncing them, "
                                                 "documents and uploads. Everything else is done with the kohda-rag command line."},
]

DESCRIPTION = """Kohda is called only by the Node backend. To try a route here, press **Authorize** and fill in:

* **X-Kohda-Key**: the shared service key (`KOHDA_SERVICE_KEY`)
* **X-Kohda-User**: base64url of `{"id", "name", "email", "role", "languages"}` for the person the call is made as (`languages`: optional, their chosen language codes, main first)
* **X-Kohda-Forward** (optional): base64url of their `cookie` / `authorization` headers, so Kohda's calls to the app run as them
* **X-Kohda-Channel** (optional): `web` | `slack_dm` | `slack_channel` | `coding`

`/ask` and `/threads/{id}/confirm` stream server-sent events when sent `Accept: text/event-stream`.
Every refusal is `{"error": {"code", "message", "details"}}`. Every answer carries an `X-Request-Id`, the id on Kohda's log lines for it.

### RAG (knowledge search and long-term memory)

Off unless `RAG_ENABLED=true` (and a database). Most of it has no route of its own: it runs inside `/ask`.

* **Inside /ask:** Hub knowledge matching the question is added before Claude sees it; Claude can call the
  `search_knowledge`, `get_document` and `search_memories` tools; the person's notes come from long-term memory; long chats are summarised.
* **Its own routes**, tagged **RAG ·** below: the person's memories and feedback, the Node backend's integrations, and the
  admin Knowledge page. They answer `503 rag_off` while RAG is off, except `GET /admin/rag/status`, which says why it's off.
* **Not over HTTP:** knowledge bases, re-indexing one document, jobs, retrieval logs, test searches and evaluation are the
  `kohda-rag` command line.
"""


# ---------------------------------------------------------------- the docs cookie


def _secret() -> bytes:
    return hmac.new(settings().service_key.encode(), b"kohda-docs-session", hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token(user: dict, now: float | None = None) -> str:
    body = {"id": user["id"], "email": user["email"], "role": user["role"], "exp": int((time.time() if now is None else now) + DOCS_HOURS * 3600)}
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    return payload + "." + _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())


def read_token(token: str | None) -> dict | None:
    """The signed-in admin, or None (missing, forged, expired, or no longer an admin role)."""
    if not token or "." not in token or not settings().service_key:
        return None
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())):
        return None
    try:
        body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    if not isinstance(body, dict) or body.get("exp", 0) < time.time() or body.get("role") not in agent().admin_roles:
        return None
    return body


# ---------------------------------------------------------------- checking the person with the app


class SignInError(Exception):
    pass


async def check_admin(email: str, password: str) -> dict:
    """Sign in to the app as the person, read who they are, sign out again. Raises SignInError with a message to show."""
    s = settings()
    base = s.api_url.rstrip("/")
    try:
        res = await hub_api.client().post(base + s.docs_sign_in_path, json={"email": email, "password": password},
                                      headers={"Accept": "application/json"})
        if res.status_code in (400, 401, 403, 422):
            raise SignInError("Wrong email or password.")
        if res.status_code == 429:
            raise SignInError("Too many tries. Wait a minute and try again.")
        if res.status_code >= 400:
            raise SignInError(f"{agent().App} couldn't sign you in ({res.status_code}).")
        # name=value of each Set-Cookie, read raw: a cookie jar would drop ones set for the app's own domain.
        cookie = "; ".join(c.split(";", 1)[0].strip() for c in res.headers.get_list("set-cookie") if "=" in c.split(";", 1)[0])
        token = (res.json() or {}).get("token") if res.headers.get("content-type", "").startswith("application/json") else None
        auth = {"cookie": cookie} if cookie else {"authorization": f"Bearer {token}"} if token else {}
        if not auth:
            raise SignInError(f"{agent().App} signed you in but gave no session.")
        session = await hub_api.client().get(base + s.docs_session_path, headers={"Accept": "application/json", **auth})
        data = session.json() if session.status_code == 200 else None
        # Kohda only needed to know who this is: end the session it just made.
        try:
            await hub_api.client().post(base + s.docs_sign_out_path, json={}, headers={"Accept": "application/json", **auth})
        except httpx.HTTPError:
            log.warning("Docs sign-in: couldn't sign the checking session out")
    except httpx.HTTPError as error:
        raise SignInError(f"Couldn't reach {agent().app}: {error.__class__.__name__}.") from error
    user = (data or {}).get("user") if isinstance(data, dict) else None
    if not isinstance(user, dict) or not user.get("id") or not user.get("email"):
        raise SignInError(f"{agent().App} didn't say who you are.")
    if user.get("role") not in agent().admin_roles:
        log.info("Docs sign-in refused for %s (role %s)", user.get("email"), user.get("role"))
        raise SignInError("The API reference is for admins only.")
    return {"id": str(user["id"]), "email": str(user["email"]), "role": str(user["role"])}


# ---------------------------------------------------------------- pages


def _login_page(error: str = "", email: str = "") -> HTMLResponse:
    note = f'<p class="err" role="alert">{html.escape(error)}</p>' if error else ""
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kohda API · sign in</title>
<style>
  body {{ font: 15px/1.5 system-ui, sans-serif; background: #f5f5f4; color: #1c1917; display: grid; place-items: center; min-height: 100vh; margin: 0; }}
  form {{ background: #fff; padding: 28px; border-radius: 12px; box-shadow: 0 1px 3px rgba(0,0,0,.1); width: min(340px, 90vw); }}
  h1 {{ font-size: 18px; margin: 0 0 4px; }} p {{ margin: 0 0 16px; color: #57534e; font-size: 13px; }}
  label {{ display: block; font-size: 13px; font-weight: 600; margin: 12px 0 4px; }}
  input {{ width: 100%; box-sizing: border-box; padding: 9px 10px; border: 1px solid #d6d3d1; border-radius: 8px; font: inherit; }}
  button {{ margin-top: 18px; width: 100%; padding: 10px; border: 0; border-radius: 8px; background: #1c1917; color: #fff; font: inherit; font-weight: 600; cursor: pointer; }}
  .err {{ color: #b91c1c; background: #fef2f2; padding: 8px 10px; border-radius: 8px; }}
</style></head><body>
<form method="post" action="/docs/login">
  <h1>Kohda API reference</h1><p>Sign in with your {html.escape(agent().App)} admin account.</p>{note}
  <label for="email">Email</label><input id="email" name="email" type="email" autocomplete="username" required value="{html.escape(email)}">
  <label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required>
  <button type="submit">Sign in</button>
</form></body></html>""", status_code=401 if error else 200, headers={"Cache-Control": "no-store"})


def install(app: FastAPI) -> None:
    """Add the signed-in docs routes. Call after every route is registered (the schema is built on first request)."""

    def signed_in(request: Request) -> dict | None:
        return read_token(request.cookies.get(COOKIE))

    def secure(request: Request) -> bool:
        return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"

    @app.get("/docs", include_in_schema=False)
    async def docs(request: Request) -> Response:
        user = signed_in(request)
        if not user:
            return RedirectResponse("/docs/login", status_code=303)
        page = get_swagger_ui_html(openapi_url="/openapi.json", title="Kohda API",
                                   swagger_ui_parameters={"docExpansion": "none", "persistAuthorization": True,
                                                          "displayRequestDuration": True, "filter": True})
        bar = (f'<form method="post" action="/docs/logout" style="position:fixed;top:10px;right:16px;z-index:10;font:13px system-ui">'
               f'{html.escape(user["email"])} · <button style="cursor:pointer">Sign out</button></form>')
        body = page.body.decode().replace("<body>", "<body>" + bar, 1)
        return HTMLResponse(body, headers={"Cache-Control": "no-store"})

    @app.get("/openapi.json", include_in_schema=False)
    async def schema(request: Request) -> Response:
        if not signed_in(request):
            return JSONResponse({"error": {"code": "unauthorized", "message": "Sign in at /docs/login."}}, status_code=401)
        return JSONResponse(app.openapi(), headers={"Cache-Control": "no-store"})

    @app.get("/docs/login", include_in_schema=False)
    async def login_page(request: Request) -> Response:
        if signed_in(request):
            return RedirectResponse("/docs", status_code=303)
        return _login_page()

    @app.post("/docs/login", include_in_schema=False)
    async def login(request: Request) -> Response:
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        email = (form.get("email") or [""])[0].strip()[:200]
        password = (form.get("password") or [""])[0][:200]
        if not settings().service_key:
            return _login_page("KOHDA_SERVICE_KEY isn't set, so sign-in is off.", email)
        if not email or not password:
            return _login_page("Enter your email and password.", email)
        try:
            user = await check_admin(email, password)
        except SignInError as error:
            return _login_page(str(error), email)
        res = RedirectResponse("/docs", status_code=303)
        res.set_cookie(COOKIE, make_token(user), max_age=DOCS_HOURS * 3600, httponly=True, samesite="strict",
                       secure=secure(request), path="/")
        return res

    @app.post("/docs/logout", include_in_schema=False)
    async def logout() -> Response:
        res = RedirectResponse("/docs/login", status_code=303)
        res.delete_cookie(COOKIE, path="/")
        return res
