"""Sign-in with Google and GitHub (OAuth 2.0 authorization code flow). Kohda asks only for who the person is: name,
verified email and picture. Connecting their Google or GitHub *data* is a separate, later step (connectors)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from kohda.cloud.models import Profile, Provider
from kohda.core.config import settings

log = logging.getLogger("kohda.cloud.oauth")


class SignInError(Exception):
    """A sentence the person can read: why signing in didn't work."""


@dataclass(frozen=True)
class ProviderInfo:
    name: Provider
    label: str
    authorize_url: str
    token_url: str
    scopes: str


PROVIDERS: dict[str, ProviderInfo] = {
    "google": ProviderInfo("google", "Google", "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
                           "openid email profile"),
    "github": ProviderInfo("github", "GitHub", "https://github.com/login/oauth/authorize", "https://github.com/login/oauth/access_token",
                           "read:user user:email"),
}


def credentials(provider: str) -> tuple[str, str]:
    s = settings()
    return {"google": (s.google_client_id, s.google_client_secret), "github": (s.github_client_id, s.github_client_secret)}.get(provider, ("", ""))


def github_org_access() -> str:
    """GitHub's page for this Kohda's OAuth app: the person's organizations, each with Grant or Request. (GitHub shows that
    list on its approval page only the first time.) It opens only for someone who has approved the app."""
    client_id = settings().github_client_id
    return f"https://github.com/settings/connections/applications/{client_id}" if client_id else ""


def configured(provider: str) -> bool:
    return provider in PROVIDERS and all(credentials(provider))


def callback_url(provider: str) -> str:
    return f"{settings().public_url.rstrip('/')}/auth/{provider}/callback"


def authorize_url(provider: str, state: str) -> str:
    p, (client_id, _) = PROVIDERS[provider], credentials(provider)
    query = {"client_id": client_id, "redirect_uri": callback_url(provider), "response_type": "code", "scope": p.scopes, "state": state}
    if provider == "google":
        query["prompt"] = "select_account"
    else:
        query["allow_signup"] = "true"
    return f"{p.authorize_url}?{urlencode(query)}"


async def profile_from_code(provider: str, code: str) -> Profile:
    """Trade the code for a token, then read who the person is. Raises SignInError."""
    p, (client_id, client_secret) = PROVIDERS[provider], credentials(provider)
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as http:
        try:
            res = await http.post(p.token_url, headers={"Accept": "application/json"}, data={
                "client_id": client_id, "client_secret": client_secret, "code": code, "grant_type": "authorization_code",
                "redirect_uri": callback_url(provider)})
            token = res.json().get("access_token") if res.status_code == 200 else None
            if not token:
                log.warning("%s token exchange failed: %s %s", provider, res.status_code, res.text[:200])
                raise SignInError(f"{p.label} didn't accept the sign-in. Please try again.")
            auth = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            return await (_google(http, auth) if provider == "google" else _github(http, auth))
        except httpx.HTTPError as error:
            log.warning("%s sign-in unreachable: %s", provider, error.__class__.__name__)
            raise SignInError(f"Couldn't reach {p.label}. Please try again.") from error


async def _google(http: httpx.AsyncClient, auth: dict) -> Profile:
    res = await http.get("https://openidconnect.googleapis.com/v1/userinfo", headers=auth)
    info = res.json() if res.status_code == 200 else {}
    if not info.get("sub") or not info.get("email") or info.get("email_verified") is not True:
        raise SignInError("Your Google account needs a verified email address.")
    return Profile(provider="google", subject=str(info["sub"]), email=info["email"], name=info.get("name") or info["email"],
                   avatar_url=info.get("picture"))


async def _github(http: httpx.AsyncClient, auth: dict) -> Profile:
    res = await http.get("https://api.github.com/user", headers=auth)
    info = res.json() if res.status_code == 200 else {}
    emails = await http.get("https://api.github.com/user/emails", headers=auth)
    rows = emails.json() if emails.status_code == 200 and isinstance(emails.json(), list) else []
    email = next((e["email"] for e in rows if e.get("primary") and e.get("verified")), None)
    if not info.get("id") or not email:
        raise SignInError("Your GitHub account needs a verified primary email address.")
    return Profile(provider="github", subject=str(info["id"]), email=email, name=info.get("name") or info.get("login") or email,
                   avatar_url=info.get("avatar_url"))
