"""Connected apps (Phase 2): a person links an app's *data* to Kohda, per workspace, each app on its own.

Three ways in:
- OAuth through the sign-in apps (Gmail, Google Calendar, Google Drive, GitHub): the same callback URL as signing in,
  so no new redirect URI; the signed state says it's a connection and which app (routes/auth.py hands it over here).
- OAuth with its own app (dotloop; Microsoft's Outlook Mail, Outlook Calendar and OneDrive, with PKCE): callback
  /auth/{dotloop|microsoft}/callback, only for connecting.
- An API key the person pastes (Follow Up Boss, Lofty, and Lob's test and live keys): checked with the service, then stored like a token.

The other apps the Hub links to (connectMLS, ShowingTime…) are listed as coming soon: Kohda has no service for them yet.
Kohda only reads, except a calendar event, an email draft, an Outlook email sent a new Follow Up Boss lead,
Slack posts and Lob mail, and those wait for Confirm."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal
from urllib.parse import urlencode, urlparse

import httpx

from kohda.cloud import oauth
from kohda.cloud.models import MULTI, Tokens, now
from kohda.cloud.repository import CloudRepo
from kohda.cloud.tokens import read_state, sign_state
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.cloud.connections")

Kind = Literal["oauth", "key"]


@dataclass(frozen=True)
class App:
    label: str
    oauth: str  # who it signs in with: "google", "github", "dotloop", "microsoft", or the app itself for a key
    scopes: str
    what: str
    kind: Kind = "oauth"
    help: str = ""  # for a key: where the person finds it
    second: str = ""  # what a second, optional key is for (Lob: test and live). Kept where OAuth's refresh token goes


_ME = "openid email"
# Connect Slack asks for both, on one "Allow" screen: the bot (the first person from a Slack workspace installs it,
# slack/install.adopt) and the person's own access (user scopes). Keep both in step with docs/slack-app-manifest.yml.
SLACK_BOT_SCOPES = ["app_mentions:read", "chat:write", "im:history", "im:read", "im:write", "channels:read",
                    "channels:join", "channels:history", "groups:history", "users:read", "users:read.email", "files:read", "files:write",
                    "reactions:write", "commands"]
SLACK_USER_SCOPES = ("search:read channels:history groups:history im:history mpim:history channels:read groups:read "
                     "im:read mpim:read users:read chat:write")
# Microsoft Graph, through the Microsoft identity platform. offline_access: a refresh token. User.Read: the account's
# email. Then only what each app needs. Another Microsoft app (To Do, Teams…) is one more entry here, with its tools in
# connectors/microsoft.py.
_MS_ME = "openid email offline_access User.Read"
APPS: dict[str, App] = {  # each connected on its own, asking only for its own permissions
    "gmail": App("Gmail", "google", f"{_ME} https://www.googleapis.com/auth/gmail.readonly "  # read and search mail
                 "https://www.googleapis.com/auth/gmail.compose",  # drafts, and sending: both after Confirm
                 "Search and read your email; write drafts or send after you confirm"),
    "google_calendar": App("Google Calendar", "google", f"{_ME} https://www.googleapis.com/auth/calendar.events",
                           "See your events; add, change or delete one after you confirm"),
    "google_drive": App("Google Drive", "google", f"{_ME} https://www.googleapis.com/auth/drive",  # all of it: to change a file they already have
                        "Find and read your files; create or change one after you confirm"),
    # GitHub's OAuth apps have no read-only scope for private repositories: "repo" is the only one that reaches them.
    # Kohda's GitHub tools read, and change only issues and comments (connectors/github.ACTIONS), whatever the scope allows.
    "github": App("GitHub", "github", "repo read:org read:user", "Your repositories; open, change or comment on issues after you confirm"),
    "followupboss": App("Follow Up Boss", "followupboss", "", "Your leads, notes and tasks; add or change them after you confirm",
                        kind="key", help="In Follow Up Boss: Admin › API › Create API Key. Paste it here."),
    "lofty": App("Lofty", "lofty", "", "Your leads and team in Lofty CRM; add or change leads, notes and tasks after you confirm", kind="key",
                 help="Your Lofty Open API key, from Lofty's integration settings (ask your Lofty admin if you can't "
                 "see it). Paste it here."),
    "lob": App("Lob", "lob", "", "Mail postcards and letters from your own Lob account, after you confirm", kind="key",
               help="In Lob: Settings › API Keys. Paste your test secret key (test_…). It makes free proofs.",
               second="Your live secret key (live_…), to print and mail for real. Lob bills your account. You can add it later."),
    # dotloop grants the scopes set on Kohda's dotloop API client; its changes need loop:write and contact:write there.
    "dotloop": App("dotloop", "dotloop", "", "Your loops, their details and tasks; create or change loops and contacts after you confirm"),
    # Slack: the person's own token (user_scope) and, on the same screen, Kohda's bot for their Slack workspace.
    "slack": App("Slack", "slack", SLACK_USER_SCOPES,
                 "Chat with Kohda in Slack; search and read your Slack; post as you after you confirm"),
    # For an onboarded app with no server of its own (database/supabase.py, firebase.py). Used only for the project whose
    # Database card it is chosen on. The scopes of Supabase's are set on its OAuth app.
    "supabase": App("Supabase", "supabase", "", "The data of your onboarded apps that use Supabase"),
    "firebase": App("Firebase", "google", f"{_ME} https://www.googleapis.com/auth/datastore "
                    "https://www.googleapis.com/auth/firebase.readonly", "The Firestore data of your onboarded apps"),
    "outlook_mail": App("Outlook Mail", "microsoft", f"{_MS_ME} Mail.ReadWrite Mail.Send",  # ReadWrite: drafts
                        "Search and read your email; write drafts or send after you confirm"),
    "outlook_calendar": App("Outlook Calendar", "microsoft", f"{_MS_ME} Calendars.ReadWrite",
                            "See your events; add, change or delete one after you confirm"),
    "onedrive": App("OneDrive", "microsoft", f"{_MS_ME} Files.ReadWrite",
                    "Find, list and read your files; create or change one after you confirm"),
}
LABELS = {name: app.label for name, app in APPS.items()}

# What the Hub links to that Kohda can't connect yet: shown as "coming soon", never stored.
SOON: dict[str, tuple[str, str]] = {
    "connectmls": ("connectMLS", "MRED listings and comps"),
    "showingtime": ("ShowingTime", "Showings and feedback"),
    "rezen": ("reZEN (Real)", "Real Broker transactions"),
    "zenlist": ("Zenlist", "Client search portal"),
    "giraffe360": ("Giraffe360", "Listing photos, 3D tours and floor plans"),
    "canva": ("Canva", "Flyers and social posts"),
    "crexi": ("Crexi", "Commercial listings"),
    "costar": ("CoStar", "Commercial data"),
}

FUB_API = "https://api.followupboss.com/v1"
LOB_API = "https://api.lob.com/v1"
LOB_TEST_ONLY = "Test key only"  # how the account of someone without a live key starts
DOTLOOP_AUTH = "https://auth.dotloop.com/oauth"
SUPABASE_OAUTH = "https://api.supabase.com/v1/oauth"
DOTLOOP_API = "https://api-gateway.dotloop.com/public/v2"
GRAPH = "https://graph.microsoft.com/v1.0"
NO_MAILBOX = ("This Google account has no Gmail inbox (its email is somewhere else, or Gmail is switched off for it). "
              "Connect a Google account that has Gmail.")


def no_mailbox(answer: str) -> bool:
    """Gmail's answers for a Google account without Gmail."""
    return any(words in answer.lower() for words in ("precondition check failed", "mail service not enabled"))


def is_google(app: str) -> bool:
    return app in APPS and APPS[app].oauth == "google"


def is_microsoft(app: str) -> bool:
    return app in APPS and APPS[app].oauth == "microsoft"


def _refreshes(app: str) -> bool:
    return is_google(app) or is_microsoft(app) or app in ("dotloop", "supabase")


class ConnectError(Exception):
    """A sentence the person can read: why connecting didn't work."""


class WrongTeam(ConnectError):
    """They chose a Slack workspace the app isn't in."""


def slack_ready() -> bool:
    s = settings()
    return bool(s.slack_client_id and s.slack_client_secret)


def slack_redirect() -> str:
    return settings().slack_redirect_uri or oauth.callback_url("slack")


def microsoft_ready() -> bool:
    s = settings()
    return bool(s.microsoft_client_id and s.microsoft_client_secret)


def microsoft_redirect() -> str:
    return settings().microsoft_redirect_uri or oauth.callback_url("microsoft")


def _microsoft_auth() -> str:
    return f"https://login.microsoftonline.com/{settings().microsoft_tenant or 'common'}/oauth2/v2.0"


def pkce_verifier(nonce: str) -> str:
    """PKCE without storing anything: the verifier is a keyed hash of the one-time nonce in the signed state (and in the
    browser's state cookie). Anyone who sees the code and the state still can't make it: it needs Kohda's secret."""
    return hmac.new(settings().session_secret.encode(), f"pkce:{nonce}".encode(), hashlib.sha256).hexdigest()


def _pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _dotloop_ready() -> bool:
    s = settings()
    return bool(s.dotloop_client_id and s.dotloop_client_secret)


def may_connect(app: str, role: str) -> bool:
    """Slack is for owners and admins (an app's: its admins). People talk to the bot there without connecting anything."""
    return app != "slack" or role.removeprefix("app:").lower() in ("owner", "admin")


def available(app: str) -> bool:
    if app not in APPS or not settings().token_key:
        return False
    a = APPS[app]
    if a.kind == "key":
        return True
    if a.oauth == "slack":
        return slack_ready()
    if a.oauth == "supabase":
        return bool(settings().supabase_client_id and settings().supabase_client_secret)
    if a.oauth == "microsoft":
        return microsoft_ready()
    return _dotloop_ready() if a.oauth == "dotloop" else oauth.configured(a.oauth)


def authorize_url(app: str, state: str) -> str:
    provider = APPS[app].oauth
    if provider == "dotloop":
        return f"{DOTLOOP_AUTH}/authorize?" + urlencode({
            "response_type": "code", "client_id": settings().dotloop_client_id, "redirect_uri": oauth.callback_url("dotloop"),
            "state": state, "redirect_on_deny": "true"})
    if provider == "supabase":
        return f"{SUPABASE_OAUTH}/authorize?" + urlencode({"response_type": "code", "client_id": settings().supabase_client_id,
                                                           "redirect_uri": oauth.callback_url("supabase"), "state": state})
    if provider == "microsoft":  # PKCE (S256); the person picks the account, so a second one can be added
        nonce = str((read_state(state) or {}).get("n") or "")
        return f"{_microsoft_auth()}/authorize?" + urlencode({
            "client_id": settings().microsoft_client_id, "response_type": "code", "redirect_uri": microsoft_redirect(),
            "response_mode": "query", "scope": APPS[app].scopes, "state": state, "prompt": "select_account",
            "code_challenge": _pkce_challenge(pkce_verifier(nonce)), "code_challenge_method": "S256"})
    if provider == "slack":  # the bot (scope) and the person's own token (user_scope), one "Allow"
        return "https://slack.com/oauth/v2/authorize?" + urlencode({
            "client_id": settings().slack_client_id, "scope": ",".join(SLACK_BOT_SCOPES), "user_scope": APPS[app].scopes,
            "redirect_uri": slack_redirect(), "state": state})
    p, (client_id, _) = oauth.PROVIDERS[provider], oauth.credentials(provider)
    query = {"client_id": client_id, "redirect_uri": oauth.callback_url(provider), "response_type": "code", "state": state,
             "scope": APPS[app].scopes}
    if provider == "google":  # a refresh token, every time (so reconnecting always works); only this app's scopes.
        query |= {"access_type": "offline", "prompt": "select_account consent"}  # and the person picks which account
    if provider == "github":  # GitHub's own account picker, not just whoever is signed in there now
        query["prompt"] = "select_account"
    return f"{p.authorize_url}?{urlencode(query)}"


def slack_person_url(state: str, redirect: str, team: str = "") -> str:
    """Slack's Allow page for an app's person: only their own access, no bot. `team`: the Slack workspace to open it on."""
    return "https://slack.com/oauth/v2/authorize?" + urlencode({
        "client_id": settings().slack_client_id, "user_scope": APPS["slack"].scopes, "redirect_uri": redirect, "state": state,
        **({"team": team} if team else {})})


def start_link(workspace_id: str, back: str, user_id: str | None = None) -> dict[str, str]:
    """Where a Connect button points, for the chat. OAuth apps: a page path behind the web app's /api (or the full
    address). Key apps: the web app's Settings, with that app's key form open. `user_id`: a chat panel's user, whose
    popup has no session cookie: the link carries a signed 10-minute ticket instead."""
    base = settings().public_url.rstrip("/")
    extra = {"ticket": sign_state({"t": "connect", "u": user_id, "w": workspace_id})} if user_id else {}
    query = urlencode({"workspace": workspace_id, "next": back, **extra})
    links = {}
    for app, a in APPS.items():
        if a.kind == "key":
            links[app] = f"/w/{workspace_id}/settings?{urlencode({'connect': app})}"
            continue
        path = f"/connections/{app}/start?{query}"
        links[app] = f"{base}{path}" if base.startswith("https://") else f"{urlparse(base).path}{path}"
    return links


def _basic(user: str, password: str = "") -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def auth_headers(app: str, token: str) -> dict[str, str]:
    """How each service wants the person's token or key."""
    if app in ("followupboss", "lob"):
        return {"Authorization": _basic(token), "Accept": "application/json"}
    if app == "lofty":
        return {"Authorization": f"token {token}", "Accept": "application/json"}
    if app == "github":
        return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


async def verify_key(app: str, key: str) -> str:
    """Check a pasted API key with the service: the account to show. Raises ConnectError."""
    name = LABELS[app]
    if app == "followupboss":
        url = f"{FUB_API}/identity"
    elif app == "lob":
        url = f"{LOB_API}/postcards?limit=1"
    else:
        url = f"{settings().lofty_api_url.rstrip('/')}/v1.0/members?limit=1"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=10.0)) as http:
            res = await http.get(url, headers=auth_headers(app, key))
    except httpx.HTTPError as error:
        raise ConnectError(f"Couldn't reach {name}. Please try again.") from error
    if res.status_code in (401, 403):
        raise ConnectError(f"{name} didn't accept that API key. Copy it again and paste the whole key.")
    if res.status_code != 200:
        log.warning("%s key check: HTTP %s %s", app, res.status_code, res.text[:200])
        raise ConnectError(f"{name} answered with an error (HTTP {res.status_code}). Please try again.")
    if app == "followupboss":
        body = res.json()
        user, account = body.get("user") or {}, body.get("account") or {}
        who = user.get("email") or user.get("name") or ""
        return f"{who} ({account['name']})" if who and account.get("name") else who or str(account.get("name") or "")
    return f"API key ending {key[-4:]}"


async def check_keys(app: str, key: str, second: str = "") -> tuple[str, Tokens]:
    """A pasted key (Lob: the test one, and a live one if they have it), checked with the service → (account to show, what
    to keep). Raises ConnectError."""
    if app != "lob":
        if second:
            raise ConnectError(f"{LABELS[app]} takes one key.")
        return await verify_key(app, key), Tokens(access=key, refresh=None, expires_at=None)
    if "_pub_" in key or "_pub_" in second:
        raise ConnectError("That's a publishable key. Copy the secret key instead (Lob › Settings › API Keys).")
    if not re.fullmatch(r"test_\w{10,}", key):
        raise ConnectError("The test key starts with test_. Copy the whole secret key from Lob › Settings › API Keys.")
    if second and not re.fullmatch(r"live_\w{10,}", second):
        raise ConnectError("The live key starts with live_. Copy the whole secret key from Lob › Settings › API Keys.")
    for one in filter(None, (key, second)):
        try:
            await verify_key(app, one)
        except ConnectError as why:
            raise ConnectError(f"{'Live' if one == second else 'Test'} key: {why}") from why
    account = f"Live key ending {second[-4:]}" if second else f"{LOB_TEST_ONLY}, ending {key[-4:]}"
    return account, Tokens(access=key, refresh=second or None, expires_at=None)


async def exchange(app: str, code: str, verifier: str = "") -> tuple[str, str, Tokens]:
    """The code from the callback → (account to show, scopes granted, tokens). Raises ConnectError. `verifier`: PKCE's,
    for Microsoft's apps."""
    if APPS[app].oauth == "microsoft":
        return await _microsoft_exchange(app, code, verifier)
    if APPS[app].oauth == "dotloop":
        return await _dotloop_exchange(code)
    if APPS[app].oauth == "supabase":
        return await _supabase_exchange(code)
    if APPS[app].oauth == "slack":
        return (await slack_exchange(code))[:3]
    provider = APPS[app].oauth
    p, (client_id, client_secret) = oauth.PROVIDERS[provider], oauth.credentials(provider)
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as http:
        try:
            res = await http.post(p.token_url, headers={"Accept": "application/json"}, data={
                "client_id": client_id, "client_secret": client_secret, "code": code, "grant_type": "authorization_code",
                "redirect_uri": oauth.callback_url(provider)})
            body = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
            access = body.get("access_token") if res.status_code == 200 else None
            if not access:
                log.warning("%s connect: token exchange failed: %s %s", provider, res.status_code, str(body)[:200])
                raise ConnectError(f"{LABELS[app]} didn't accept the connection. Please try again.")
            auth = {"Authorization": f"Bearer {access}", "Accept": "application/json"}
            if provider == "google":
                info = (await http.get("https://openidconnect.googleapis.com/v1/userinfo", headers=auth)).json()
                account = str(info.get("email") or "").lower()
                if not account:  # the account's name tells several apart
                    raise ConnectError(f"Google didn't say which account that is. Please connect {LABELS[app]} again.")
                if app == "gmail":  # said now, not at the first email
                    box = await http.get("https://gmail.googleapis.com/gmail/v1/users/me/profile", headers=auth)
                    if box.status_code == 400 and no_mailbox(box.text):
                        raise ConnectError(f"{account}: {NO_MAILBOX}")
            else:
                info = (await http.get("https://api.github.com/user", headers=auth)).json()
                account = str(info.get("login") or "")
        except httpx.HTTPError as error:
            raise ConnectError(f"Couldn't reach {LABELS[app]}. Please try again.") from error
    scopes = str(body.get("scope") or "").replace(",", " ")
    seconds = body.get("expires_in")
    expires = now() + timedelta(seconds=int(seconds)) if seconds else None
    return account, scopes, Tokens(access=access, refresh=body.get("refresh_token"), expires_at=expires)


async def _slack_access(code: str, redirect: str) -> tuple[dict, dict, Tokens, str]:
    """Slack's answer to the code, who they are there (auth.test), their tokens, and the account to show. `redirect`: the
    address the start gave Slack (from the signed state): Slack wants the very same one here, and the start may have run on
    another Kohda server than this one."""
    s = settings()
    redirect = redirect or slack_redirect()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as http:
            res = await http.post("https://slack.com/api/oauth.v2.access", data={
                "client_id": s.slack_client_id, "client_secret": s.slack_client_secret, "code": code,
                "redirect_uri": redirect})
            body = res.json() if res.status_code == 200 else {}
            person = body.get("authed_user") or {}
            if not body.get("ok") or not person.get("access_token"):
                log.warning("slack connect: exchange refused: %s (redirect_uri %r)", body.get("error"), redirect)
                raise ConnectError("Slack didn't accept the connection. Please try again.")
            me = (await http.post("https://slack.com/api/auth.test",
                                  headers={"Authorization": f"Bearer {person['access_token']}"})).json()
    except httpx.HTTPError as error:
        raise ConnectError("Couldn't reach Slack. Please try again.") from error
    team = (body.get("team") or {}).get("name") or me.get("team") or ""
    account = f"{me.get('user') or ''} in {team}".strip() if team else str(me.get("user") or "")
    seconds = person.get("expires_in")  # only when the Slack app turned on token rotation
    return body, me, Tokens(access=person["access_token"], refresh=person.get("refresh_token"),
                            expires_at=now() + timedelta(seconds=int(seconds)) if seconds else None), account


async def slack_exchange(code: str, redirect: str = "") -> tuple[str, str, Tokens, dict | None]:
    """The person's connection, and the bot Slack handed out on the same "Allow" (None if it didn't):
    {token, team_id, team_name, bot_user_id, scopes}."""
    body, me, tokens, account = await _slack_access(code, redirect)
    team_id = (body.get("team") or {}).get("id")
    bot = ({"token": body["access_token"], "team_id": team_id, "team_name": (body.get("team") or {}).get("name") or me.get("team") or team_id,
            "bot_user_id": body.get("bot_user_id"), "scopes": str(body.get("scope") or "")}
           if body.get("access_token") and body.get("token_type") == "bot" and team_id else None)
    return account, str(body["authed_user"].get("scope") or ""), tokens, bot


async def slack_person(code: str, redirect: str = "") -> tuple[str, str, Tokens, str, str]:
    """An app's person's own connection: (account to show, scopes, tokens, Slack workspace id, their Slack user id)."""
    body, me, tokens, account = await _slack_access(code, redirect)
    return (account, str(body["authed_user"].get("scope") or ""), tokens, str((body.get("team") or {}).get("id") or me.get("team_id") or ""),
            str(body["authed_user"].get("id") or me.get("user_id") or ""))


async def _microsoft_token(http: httpx.AsyncClient, form: dict[str, str]) -> dict[str, Any]:
    s = settings()
    res = await http.post(f"{_microsoft_auth()}/token", headers={"Accept": "application/json"}, data={
        "client_id": s.microsoft_client_id, "client_secret": s.microsoft_client_secret, **form})
    body = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    if res.status_code != 200 or not body.get("access_token"):
        log.warning("microsoft token call failed: %s %s", res.status_code, str(body.get("error") or "")[:100])
        return {}
    return body


async def _microsoft_exchange(app: str, code: str, verifier: str) -> tuple[str, str, Tokens]:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as http:
            body = await _microsoft_token(http, {"grant_type": "authorization_code", "code": code, "scope": APPS[app].scopes,
                                                 "redirect_uri": microsoft_redirect(), "code_verifier": verifier})
            if not body:
                raise ConnectError(f"Microsoft didn't accept the {LABELS[app]} connection. Please try again.")
            me = await http.get(f"{GRAPH}/me", params={"$select": "mail,userPrincipalName"},
                                headers=auth_headers(app, body["access_token"]))
            info = me.json() if me.status_code == 200 else {}
    except httpx.HTTPError as error:
        raise ConnectError("Couldn't reach Microsoft. Please try again.") from error
    account = str(info.get("mail") or info.get("userPrincipalName") or "").lower()
    if not account:  # the account's name tells several apart
        raise ConnectError(f"Microsoft didn't say which account that is. Please connect {LABELS[app]} again.")
    expires = now() + timedelta(seconds=int(body.get("expires_in") or 3600))
    return account, str(body.get("scope") or ""), Tokens(access=body["access_token"], refresh=body.get("refresh_token"),
                                                         expires_at=expires)


async def _supabase_token(http: httpx.AsyncClient, form: dict[str, str]) -> dict[str, Any]:
    s = settings()
    res = await http.post(f"{SUPABASE_OAUTH}/token", data=form, headers={
        "Authorization": _basic(s.supabase_client_id, s.supabase_client_secret), "Accept": "application/json"})
    body = res.json() if res.status_code < 300 else {}
    if not body.get("access_token"):
        log.warning("supabase token call failed: %s", res.status_code)
    return body


async def _supabase_exchange(code: str) -> tuple[str, str, Tokens]:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as http:
            body = await _supabase_token(http, {"grant_type": "authorization_code", "code": code,
                                                "redirect_uri": oauth.callback_url("supabase")})
            if not body.get("access_token"):
                raise ConnectError("Supabase didn't accept the connection. Please try again.")
            got = await http.get("https://api.supabase.com/v1/organizations", headers=auth_headers("supabase", body["access_token"]))
            names = [str(o.get("name")) for o in got.json()] if got.status_code == 200 else []
    except httpx.HTTPError as error:
        raise ConnectError("Couldn't reach Supabase. Please try again.") from error
    expires = now() + timedelta(seconds=int(body.get("expires_in") or 3600))
    return (", ".join(names)[:200] or "Supabase", str(body.get("scope") or ""),
            Tokens(access=body["access_token"], refresh=body.get("refresh_token"), expires_at=expires))


async def _dotloop_token(http: httpx.AsyncClient, params: dict[str, str]) -> dict[str, Any]:
    """dotloop's token calls: HTTP Basic with Kohda's client, every parameter in the query string."""
    s = settings()
    res = await http.post(f"{DOTLOOP_AUTH}/token?{urlencode(params)}",
                          headers={"Authorization": _basic(s.dotloop_client_id, s.dotloop_client_secret), "Accept": "application/json"})
    body = res.json() if res.status_code == 200 else {}
    if not body.get("access_token"):
        log.warning("dotloop token call failed: %s", res.status_code)
    return body


async def _dotloop_exchange(code: str) -> tuple[str, str, Tokens]:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as http:
            body = await _dotloop_token(http, {"grant_type": "authorization_code", "code": code,
                                               "redirect_uri": oauth.callback_url("dotloop")})
            if not body.get("access_token"):
                raise ConnectError("dotloop didn't accept the connection. Please try again.")
            me = await http.get(f"{DOTLOOP_API}/account", headers=auth_headers("dotloop", body["access_token"]))
            data = (me.json() or {}).get("data") or {} if me.status_code == 200 else {}
    except httpx.HTTPError as error:
        raise ConnectError("Couldn't reach dotloop. Please try again.") from error
    expires = now() + timedelta(seconds=int(body.get("expires_in") or 43_000))
    return (str(data.get("email") or ""), str(body.get("scope") or ""),
            Tokens(access=body["access_token"], refresh=body.get("refresh_token"), expires_at=expires))


async def revoke_dotloop(access: str) -> None:
    s = settings()
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            await http.post(f"{DOTLOOP_AUTH}/token/revoke?{urlencode({'token': access})}",
                            headers={"Authorization": _basic(s.dotloop_client_id, s.dotloop_client_secret)})
    except httpx.HTTPError:
        log.warning("dotloop revoke unreachable; the connection is deleted from Kohda anyway")


def owner(caller: Caller) -> tuple[str, str] | None:
    ws, _, user = caller.id.partition(":")
    return (ws, user) if ws.startswith("wsp_") and user else None


_repo: CloudRepo | None = None


def use(repo: CloudRepo | None) -> None:
    """cloud/app.start puts the repository here, so the chat's tools can reach a person's tokens."""
    global _repo
    _repo = repo


def several(app: str) -> bool:
    return app in MULTI


async def connected(caller: Caller) -> dict[str, tuple[str, ...]]:
    """The person's connected apps, each with its accounts (the default first)."""
    who = owner(caller)
    if not who or not _repo or not settings().token_key:
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for c in await _repo.connections(*who):
        out[c.provider] = (*out.get(c.provider, ()), c.account)
    return out


def _granted(app: str, scopes: str) -> str:
    """What to ask Microsoft for when refreshing: what the person allowed, not what the app asks for today. Asking for
    more (a permission added since) would be refused, and the connection would stop working."""
    return f"{scopes} offline_access" if scopes else APPS[app].scopes


async def _saved_scopes(who: Any, app: str, account: str) -> str:
    return next((c.scopes for c in await _repo.connections(*who) if c.provider == app and c.account == account), "")  # type: ignore[union-attr]


async def access_token(caller: Caller, app: str, *, account: str | None = None, force_refresh: bool = False,
                       second: bool = False) -> str:
    """A working token (or key) for this person's connection: the named account's, or the app's default. `second`: Lob's
    live key, "" if they only gave a test one. Google's and
    dotloop's (and Microsoft's) are refreshed when they expire. KohdaError if none; one that can't be refreshed is marked
    for Settings ("Needs reconnecting")."""
    who = owner(caller)
    key = settings().token_key
    found = await _repo.connection_tokens(*who, app, key, account) if who and _repo and key else None
    name = LABELS.get(app, app)
    if not found:
        raise KohdaError(409, "not_connected", f"{name}{f' ({account})' if account else ''} isn't connected in this workspace.")
    if second:
        return found.refresh or ""
    soon = found.expires_at is not None and found.expires_at < now() + timedelta(seconds=60)
    if not _refreshes(app) or not (soon or force_refresh):
        return found.access
    if (is_google(app) or is_microsoft(app)) and found.account:  # which one to connect again
        name = f"{name} ({found.account})"
    if not found.refresh:
        await _repo.mark_reconnect(*who, app, found.account)  # type: ignore[union-attr, misc]
        raise KohdaError(409, "reconnect", f"The {name} connection has expired. Connect it again.")
    async with httpx.AsyncClient(timeout=20.0) as http:
        if app == "dotloop":
            body = await _dotloop_token(http, {"grant_type": "refresh_token", "refresh_token": found.refresh})
        elif is_microsoft(app):  # a new refresh token comes back each time
            body = await _microsoft_token(http, {"grant_type": "refresh_token", "refresh_token": found.refresh,
                                                 "scope": _granted(app, await _saved_scopes(who, app, found.account))})
        elif app == "supabase":
            body = await _supabase_token(http, {"grant_type": "refresh_token", "refresh_token": found.refresh})
        else:
            client_id, client_secret = oauth.credentials("google")
            res = await http.post(oauth.PROVIDERS["google"].token_url, data={
                "client_id": client_id, "client_secret": client_secret, "refresh_token": found.refresh,
                "grant_type": "refresh_token"})
            body = res.json() if res.status_code == 200 else {}
            if not body.get("access_token"):
                log.warning("google refresh failed: %s", res.status_code)
    if not body.get("access_token"):
        await _repo.mark_reconnect(*who, app, found.account)  # type: ignore[union-attr, misc]
        raise KohdaError(409, "reconnect", f"The {name} connection has expired or was removed. Connect it again.")
    expires = now() + timedelta(seconds=int(body.get("expires_in") or 3600))
    if body.get("refresh_token"):  # dotloop and Microsoft hand out a new refresh token each time
        mine = next((c for c in await _repo.connections(*who)  # type: ignore[union-attr, misc]
                     if c.provider == app and c.account == found.account), None)
        await _repo.save_connection(*who, app, mine.account if mine else found.account, mine.scopes if mine else "",  # type: ignore[union-attr, arg-type, misc]
                                    Tokens(body["access_token"], body["refresh_token"], expires), key)
    else:
        await _repo.update_access(*who, app, found.account, body["access_token"], expires, key)  # type: ignore[union-attr]
    return body["access_token"]
