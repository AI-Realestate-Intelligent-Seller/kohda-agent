"""The chat panel inside an onboarded app (Phase 5).

The app's page (public/kohda-panel.js, from its script tag):
  GET  /panel/{publicId}/theme                     the app's own colours, for the chat button (no sign-in)
  POST /panel/{publicId}/access  {token, name?, email?}   may this person use it: yes, confirm (an emailed code first) or no
  POST /panel/{publicId}/code    {token, origin}   emails that code to a workspace member
  POST /panel/{publicId}/session {token, origin}   the app's signed word for who is signed in → a panel session
                                                   (a bearer token for the panel's iframe), the workspace and the app
Owners and admins (members read):
  GET  /workspaces/{id}/projects/{pid}/panel          settings, the app's actions with each role's access, usage
  PUT  /workspaces/{id}/projects/{pid}/panel          {enabled, origins, apiBase, roles, roleSwitches, dismiss}
  POST /workspaces/{id}/projects/{pid}/panel/install  Add the chatbot (one click, nothing asked)
  POST /workspaces/{id}/projects/{pid}/panel/secret   a new signing secret, shown once (the old one stops working)"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from kohda.agent_folder.skills import Welcome
from kohda.api.tracing import TracedRoute
from kohda.cloud import connections
from kohda.cloud.models import User, now
from kohda.cloud.routes.views import user_view
from kohda.cloud.security import Me, Repo, member_of
from kohda.cloud.tokens import new_session_token
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.panel import access, owner
from kohda.panel import service as panels
from kohda.panel import tokens
from kohda.panel.repository import Panel
from kohda.projects import app_pack
from kohda.projects import service as projects
from kohda.projects.models import Project

router = APIRouter(tags=["Chat panel"], route_class=TracedRoute)
SESSION_HOURS = 12
ORIGIN = re.compile(r"^https?://[a-z0-9.-]+(:\d{1,5})?$", re.IGNORECASE)
API_BASE = re.compile(r"^(/(?!/)[\w./-]*|https?://[a-z0-9.-]+(:\d{1,5})?(/[\w./-]*)?)$", re.IGNORECASE)
Role = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=40)]


class SessionBody(BaseModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=8000)]
    origin: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
    # from the page, shown only when the sign-in token has none (Clerk's tokens carry no name or email by default)
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=320)] | None = None


class OpenBody(SessionBody):
    code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None = None  # from the email, to prove it's theirs


class PanelBody(BaseModel):
    enabled: bool
    origins: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = Field(default_factory=list, max_length=20)
    apiBase: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    roles: list[Role] = Field(default_factory=list, max_length=30)
    roleSwitches: dict[Role, dict[str, bool]] = Field(default_factory=dict)
    dismiss: list[str] = Field(default_factory=list, max_length=20)  # waiting addresses the owner said aren't theirs
    openToUsers: bool | None = None  # everyone signed in to the app; left out = as it was
    resetSignIn: bool = False  # trust the next valid sign-in's service instead of the pinned one


class InstallBody(BaseModel):
    data: bool = True  # also connect the app's own database, through the app


def _origin(value: str) -> str:
    return value.rstrip("/").lower()


async def _approved(project: Project):
    pr = projects.repo()
    return await pr.profile(project.id, project.approved_profile_id) if pr and project.approved_profile_id else None


def _colours(project: Project, sp) -> dict | None:
    """The newest scan's colours; for a project onboarded before they were kept there, the approved profile's."""
    if project.colours:
        return project.colours
    found = sp.effective().colours if sp else None
    return found.model_dump(mode="json") if found and found.found else None


# ---------------------------------------------------------------- the app's page


@router.get("/panel/{public_id}/theme", summary="The app's colours for the chat button, before anyone opens the chat")
async def theme(public_id: str, response: Response, trying: Annotated[str | None, Query(alias="pass", max_length=200)] = None) -> dict:
    panel = await panels.repo().by_public_id(public_id)
    pr = projects.repo()
    where = panel if panel and panel.enabled else await _visitor_site(public_id, trying)
    project = await pr.project_by_id(where.project_id) if where and pr else None
    # any site may read it: these are the colours the app already shows everyone, and no cookie is involved
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Cache-Control"] = "public, max-age=300"
    colours = _colours(project, await _approved(project)) if project else None
    looks = {"light": colours["light"], "dark": colours["dark"]} if colours else {"light": {}, "dark": {}}
    # team only: the script asks /access first, and shows the button to the team alone
    if project and project.kind == "repo":  # the chat opens by itself for someone new (an app with its own welcome decides that itself)
        looks["welcome"] = True
    return {**looks, "open": False} if panel and panel.enabled and not panel.open_to_users else looks


async def _visitor_site(public_id: str, trying: str | None = None):
    """The public website's chat has the same button, in the same colours."""
    from kohda.visitors import service as visitors

    site = await visitors.repo().by_public_id(public_id) if public_id.startswith("vis_") else None
    return site if site and (site.enabled or visitors.pass_opens(trying, public_id)) else None


@dataclass
class _Person:
    panel: Panel
    project: Project
    origin: str
    who: tokens.AppUser


async def _person(public_id: str, body: SessionBody) -> _Person:
    """The app's word for who is signed in on its page, checked."""
    panel = await panels.repo().by_public_id(public_id)
    pr = projects.repo()
    project = await pr.project_by_id(panel.project_id) if panel and pr else None
    if not panel or not project or not panel.enabled:
        raise KohdaError(404, "panel_off", "This chat panel isn't switched on.")
    origin = _origin(body.origin)
    if origin not in {_origin(o) for o in panel.origins}:
        if ORIGIN.match(origin):  # the owner sees it in the panel settings and allows it with one click
            await panels.repo().wait(project.id, origin)
        raise KohdaError(403, "origin_not_allowed", f"The chat isn't allowed on {origin} yet. The project's owner can "
                         "allow it in Kohda (Chat panel).")
    secret = await panels.repo().secret(project.id)
    try:
        if secret:
            who = tokens.verify(body.token, secret, panel.public_id)
        elif panel.auth_provider:  # a hosted sign-in service: its own public keys
            from kohda.panel import hosted

            who, iss = await hosted.verify(body.token, panel.auth_provider, panel.auth_issuer, panel.origins)
            if not panel.auth_issuer:  # the first valid sign-in pins the service (the owner sees it and can reset it)
                panel.auth_issuer = iss
                await panels.repo().save(panel)
            if not who.name or not who.email:
                who = tokens.AppUser(external_id=who.external_id, name=who.name or (body.name or "").strip() or "Guest",
                                     email=who.email or (body.email or ""), role=who.role,
                                     email_verified=who.email_verified)  # the page's email is never verified
        elif panel.app_path:  # "Add the chatbot": the app checks its own tokens
            who = await panels.verify_with_app(origin, panel.app_path, body.token)
        else:
            raise KohdaError(409, "no_secret", "The panel isn't set up yet: use Add the chatbot in Kohda.")
    except tokens.BadToken as e:
        raise KohdaError(401, "bad_token", str(e)) from e
    return _Person(panel, project, origin, who)


async def _user(p: _Person, r) -> tuple[access.Access, User | None]:
    """May they use it, and who they are to Kohda. Nothing is kept of someone who may not."""
    may = await access.of(p.panel, p.project.workspace_id, p.who.email, p.who.email_verified, r)
    if may == "no":
        return may, None
    user = await panels.repo().app_user(p.project.id, p.who.external_id, p.who.email, p.who.name, p.who.role, p.who.email_verified)
    return ("yes" if may == "yes" or user.email_verified else may), user  # with a code they typed before


@router.post("/panel/{public_id}/access", summary="May the person signed in to the app use Kohda there? Asked by the app's page, for the button")
async def may_use(public_id: str, request: Request, response: Response, r: Repo) -> dict:
    # Any page may ask, with no cookie: the answer is only about the token it sends. Plain text, so browsers ask once.
    response.headers["Access-Control-Allow-Origin"] = "*"
    raw = await request.body()
    try:
        body = SessionBody.model_validate_json(raw[:20_000])
    except ValidationError as e:
        raise KohdaError(400, "bad_request", "The page didn't say who is signed in.") from e
    return {"access": (await _user(await _person(public_id, body), r))[0]}


@router.post("/panel/{public_id}/code", summary="Email a code to a workspace member whose email the app's sign-in doesn't vouch for")
async def send_code(public_id: str, body: SessionBody, r: Repo) -> dict:
    p = await _person(public_id, body)
    may, user = await _user(p, r)
    member = await access.member_for(p.project.workspace_id, p.who.email, r)
    if may == "no" or not user or not member:
        raise KohdaError(403, "team_only", access.CLOSED)
    if may == "confirm" and (problem := await owner.send_code(user.id, member, p.project.name)):
        raise KohdaError(429, "code_not_sent", problem)
    return {"email": p.who.email}


@router.post("/panel/{public_id}/session", summary="Open a chat panel session for the app's signed-in person")
async def session(public_id: str, body: OpenBody, request: Request, r: Repo) -> dict:
    person = await _person(public_id, body)
    panel, project, origin, who = person.panel, person.project, person.origin, person.who
    may, user = await _user(person, r)
    if may == "confirm" and user and body.code:
        if problem := await owner.check_code(user.id, body.code, who.email):
            raise KohdaError(403, "bad_code", problem)
        may, user = "yes", replace(user, email_verified=True)
    if may == "confirm":
        raise KohdaError(403, "confirm_email", f"Kohda is only for this app's team here. To check it's you, it can email a code to {who.email}.")
    if may == "no" or not user:
        raise KohdaError(403, "team_only", access.CLOSED if who.email else
                         "Kohda is only for this app's own team right now, and the app doesn't tell Kohda your email.")
    token, token_hash = new_session_token()
    await r.add_session(user.id, token_hash, now() + timedelta(hours=SESSION_HOURS), request.headers.get("user-agent"))
    await panels.repo().count(project.id, user.id)
    sp = await _approved(project)
    p = sp.effective() if sp else None
    app = app_pack.folder_of(project, sp).agent if sp and project.kind == "app" else None
    return {
        "session": token, "expiresInSeconds": SESSION_HOURS * 3600, "origin": origin, "apiBase": panel.api_base,
        "user": {**user_view(user), "role": who.role},
        "workspace": {"id": project.workspace_id, "name": project.name, "role": "panel", "createdAt": project.created_at.isoformat()},
        "project": {"id": project.id, "name": (p.name if p and p.name else project.name)},
        "colours": _colours(project, sp),
        "promptIdeas": (p.prompt_ideas[:6] if p else []),
        # where the app itself takes files (videos and big ones too), for the paperclip and for its actions
        "uploads": app.uploads if app else "",
        "speak": app.speak if app else "",  # the app reads answers aloud in its own voice
        "welcome": _welcome(app.welcome, who.name) if app and app.welcome else panels.first_welcome(p, who.name) if p and not app else None,
    }


def _welcome(w: Welcome, name: str) -> dict:
    """The app's welcome for someone new, with only the apps this Kohda can connect."""
    first = "" if name == "Guest" else name.split(" ")[0]
    text = w.text.replace("{name}", first) if first else re.sub(r",? ?\{name\}", "", w.text)
    return {"title": w.title, "text": text, "tour": w.tour, "topics": [{"label": label, "ask": ask} for label, ask in w.topics],
            "connect": [a for a in w.connect if a in connections.APPS and connections.available(a)]}


# ---------------------------------------------------------------- settings


async def _project(workspace_id: str, project_id: str, me, r, manage: bool = False) -> Project:
    ws = await member_of(workspace_id, me, r)
    pr = projects.repo()
    project = await pr.project(ws.id, project_id) if pr else None
    if not project:
        raise KohdaError(404, "not_found", "No such project.")
    if manage and ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can change the chat panel.")
    return project


async def _view(project: Project, panel: Panel) -> dict:
    sp = await _approved(project)
    on = sp.switches() if sp else {}
    roles = panels.known_roles(sp, panel)
    actions = [{"key": e.key, "method": e.method, "path": e.path, "summary": e.summary, "change": e.change,
                "learnedRoles": e.roles, "on": bool(on.get(e.key)), "blocked": e.blocked,
                "roles": {role: panels.role_may(e, panel, role) for role in roles}}
               for e in (sp.effective().endpoints if sp else [])]
    base = settings().web_url.rstrip("/")
    return {
        "enabled": panel.enabled, "openToUsers": panel.open_to_users, "publicId": panel.public_id, "origins": panel.origins, "apiBase": panel.api_base,
        "roles": roles, "roleSwitches": panel.role_switches, "hasSecret": panel.has_secret, "approved": bool(sp),
        "appPath": panel.app_path, "waitingOrigins": panel.waiting_origins,
        "signIn": {"provider": panel.auth_provider, "issuer": panel.auth_issuer} if panel.auth_provider else None,
        "actions": actions, "kohdaUrl": base,
        "scriptTag": f'<script src="{base}/kohda-panel.js" data-panel="{panel.public_id}" data-token-url="/api/kohda-token" defer></script>',
        "usage": await panels.repo().usage(project.id, 30),
        **await _install_view(project, panel),
        "notLive": await _not_live(project),
    }


async def _not_live(project: Project) -> str:
    """Merged, but the app's own server still runs the older code: what Kohda saw when it looked for its route there."""
    from kohda.database import chat as databases

    r = databases.repo()
    link = await r.link(project.id) if r else None
    return link.error if link and link.state == "waiting" else ""


async def _install_view(project: Project, panel: Panel) -> dict:
    from kohda.coding import service as desk

    if not panel.install_task_id or not desk._repo:
        return {"install": None, "missing": False}
    task = await desk.repo().get(project.id, panel.install_task_id)
    return {"install": {"taskId": task.id, "number": task.number, "status": task.status, "prUrl": task.pr_url} if task else None,
            "missing": await projects.chat_missing(project, task)}


@router.get("/workspaces/{workspace_id}/projects/{project_id}/panel")
async def read(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    project = await _project(workspace_id, project_id, me, r)
    panel = await panels.repo().panel(project.id) or await panels.repo().create(project.id)
    return await _view(project, panel)


@router.put("/workspaces/{workspace_id}/projects/{project_id}/panel")
async def save(workspace_id: str, project_id: str, body: PanelBody, me: Me, r: Repo) -> dict:
    project = await _project(workspace_id, project_id, me, r, manage=True)
    panel = await panels.repo().panel(project.id) or await panels.repo().create(project.id)
    origins = sorted({_origin(o) for o in body.origins if o})
    bad = [o for o in origins if not ORIGIN.match(o)]
    if bad:
        raise KohdaError(400, "bad_origin", f"{bad[0]} isn't an address like https://app.example.com.")
    if body.apiBase and not API_BASE.match(body.apiBase):
        raise KohdaError(400, "bad_api_base", "The API address is a path like /api, or an address like https://api.example.com.")
    if body.enabled and not origins and not panel.app_path and not panel.auth_provider:
        raise KohdaError(400, "origins_required", "Add the app's address (where its pages are) before switching the panel on.")
    if body.enabled and not panel.has_secret and not panel.app_path and not panel.auth_provider:
        raise KohdaError(400, "no_secret", "Make the signing secret first: the app's server needs it.")
    panel.enabled, panel.origins, panel.api_base = body.enabled, origins, body.apiBase.rstrip("/")
    if body.openToUsers is not None:
        panel.open_to_users = body.openToUsers
    if body.resetSignIn:
        panel.auth_issuer = ""
    panel.waiting_origins = [o for o in panel.waiting_origins if o not in origins and _origin(o) not in {_origin(d) for d in body.dismiss}]
    panel.roles = sorted(set(body.roles))
    panel.role_switches = {role: dict(s) for role, s in body.roleSwitches.items()}
    await panels.repo().save(panel)
    return await _view(project, await panels.repo().panel(project.id))  # type: ignore[arg-type]


@router.post("/workspaces/{workspace_id}/projects/{project_id}/panel/install", status_code=201,
             summary="Add the chatbot: one click. A coding task puts the panel in the app; merging it switches it on")
async def install(workspace_id: str, project_id: str, me: Me, r: Repo, body: InstallBody | None = None) -> dict:
    from kohda.coding import service as desk
    from kohda.database import auto
    from kohda.database import chat as databases

    project = await _project(workspace_id, project_id, me, r, manage=True)
    sp = await _approved(project)
    if not sp:
        raise KohdaError(409, "not_approved", "Approve the project's profile first: the panel uses the approved one.")
    panel = await panels.repo().panel(project.id) or await panels.repo().create(project.id)
    if panel.install_task_id:
        running = await desk.repo().get(project.id, panel.install_task_id)
        if running and running.status in ("planning", "plan_ready", "building", "ready"):
            raise KohdaError(409, "install_running", f"Task #{running.number} is already adding the chatbot.")
    ws = await member_of(workspace_id, me, r)
    data = (body or InstallBody()).data and auto.available() and not await databases.repo().get(project.id)  # type: ignore[union-attr]
    task = await desk.create(ws.id, project, desk.caller_for(ws.id, me.id, ws.role), me.id, panels.INSTALL_TITLE,
                             panels.install_request(panel, sp, settings().web_url.rstrip("/"),
                                                    auto.section(panel.public_id) if data else ""), None, plan=False)
    if data:
        await auto.begin(project.id, task.id, me.id)
    panel = await panels.repo().panel(project.id)  # type: ignore[assignment]
    panel.install_task_id = task.id  # type: ignore[union-attr]
    await panels.repo().save(panel)  # type: ignore[arg-type]
    return {"task": task.as_json(), "panel": await _view(project, panel)}  # type: ignore[arg-type]


@router.post("/workspaces/{workspace_id}/projects/{project_id}/panel/secret")
async def new_secret(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    project = await _project(workspace_id, project_id, me, r, manage=True)
    if not await panels.repo().panel(project.id):
        await panels.repo().create(project.id)
    return {"secret": await panels.repo().new_secret(project.id)}
