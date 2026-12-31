"""Visitor mode (visitors/): Kohda on a project's public website, for people who aren't signed in.

The website's visitors (no account, no cookie):
  POST /visit/{publicId}/open {origin, visitor, chat?}               the chat's name and colours, and the chat so far
  POST /visit/{publicId}/ask  {origin, visitor, chat?, text, files?} one question, with up to 3 files [{name, type, data: base64}]
  POST /visit/{publicId}/transcribe  multipart: audio, origin, visitor, language?, pass?   → {text}
  POST /visit/{publicId}/speak {origin, visitor, chat}               the last answer read aloud, as MP3
  POST /visit/{publicId}/send {origin, visitor, chat, name, email, message}   the message form
Owners and admins (members may read the settings, not the messages):
  GET, PUT /workspaces/{ws}/projects/{pid}/visitors · POST …/install · POST …/read · POST …/messages/{id}/retry · DELETE …/messages/{id}
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Form, Request, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import voice
from kohda.cloud.routes.panel import ORIGIN, _colours, _origin, _project
from kohda.cloud.routes.voice import AUDIO
from kohda.cloud.security import Me, Repo, member_of
from kohda.cloud.settings import settings_for
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.projects import service as projects
from kohda.projects.models import Project
from kohda.visitors import extras, greeting
from kohda.visitors import service as visitors
from kohda.visitors.repository import Chat, Site

router = APIRouter(tags=["Visitor chat"], route_class=TracedRoute)

Origin = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Visitor = Annotated[str, StringConstraints(pattern=r"^[\w-]{16,64}$")]
ChatId = Annotated[str, StringConstraints(pattern=r"^vch_[\w-]{10,60}$")]


class OpenBody(BaseModel):
    origin: Origin
    visitor: Visitor
    chat: ChatId | None = None
    pass_: Annotated[str, StringConstraints(max_length=200)] | None = Field(default=None, alias="pass")  # from Kohda's own pages


class FileBody(BaseModel):
    name: Annotated[str, StringConstraints(max_length=300)]
    type: Annotated[str, StringConstraints(max_length=150)]
    data: Annotated[str, StringConstraints(max_length=extras.MAX_BYTES * 4 // 3 + 8)]


class AskBody(OpenBody):
    files: list[FileBody] = Field(default_factory=list, max_length=extras.MAX_FILES)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=visitors.MAX_TEXT)]
    page: Annotated[str, StringConstraints(max_length=300, pattern=r"^(/[^\s<>\"\[\]]*)?$")] = ""  # the website's page they are on


class SpeakBody(OpenBody):
    chat: ChatId  # type: ignore[assignment]


class SendBody(OpenBody):
    chat: ChatId  # type: ignore[assignment]
    name: Annotated[str, StringConstraints(max_length=100)]
    email: Annotated[str, StringConstraints(max_length=200)]
    message: Annotated[str, StringConstraints(max_length=3000)]


def _address(request: Request) -> str | None:
    """The visitor's internet address, only from the header Cloudflare (in front of Render) sets itself: X-Forwarded-For
    can be made up, and without a proxy header every visitor would look like the same one."""
    return request.headers.get("cf-connecting-ip")


def _trying(public_id: str, body: OpenBody) -> bool:
    return visitors.pass_opens(body.pass_, public_id)


async def _open(public_id: str, body: OpenBody) -> tuple[Site, Project]:
    site = await visitors.site_for(public_id, _origin(body.origin), _trying(public_id, body))
    pr = projects.repo()
    project = await pr.project_by_id(site.project_id) if pr else None
    if not project:
        raise KohdaError(404, "visitors_off", "This chat isn't switched on.")
    return site, project


def _chat(chat: Chat | None) -> dict:
    return {"chat": chat.id if chat else None, "draft": chat.draft if chat else None,
            # of an attached file only its name: the visitor has the rest
            "messages": [{"role": m["role"], "text": m["text"], **({"files": [f["name"] for f in m["files"]]} if m.get("files") else {})}
                         for m in chat.messages if m["role"] != "note"] if chat else [],
            "sent": bool(chat and chat.messages and chat.messages[-1]["role"] == "note")}


@router.post("/visit/{public_id}/open", summary="Open the visitor chat on the website")
async def open_chat(public_id: str, body: OpenBody, r: Repo) -> dict:
    site, project = await _open(public_id, body)
    pr = projects.repo()
    sp = await pr.profile(project.id, project.approved_profile_id) if pr and project.approved_profile_id else None
    visitors.greet_later(site)  # a website read before there were greetings
    name = visitors.name_for(site, project)
    return {"name": name, "welcome": greeting.of(site, name), "home": site.origins[0] if site.origins else "", "colours": _colours(project, sp), "contactUrl": site.contact_url,
            "voice": voice.status() if await _voice_on(project, r) else {"transcribe": False, "speak": False, "off": True},
            **_chat(await visitors.opened(site, body.visitor, body.chat))}


@router.post("/visit/{public_id}/ask", summary="A visitor's question")
async def ask(public_id: str, body: AskBody, request: Request) -> dict:
    site, project = await _open(public_id, body)
    return _chat(await visitors.ask(site, project, body.visitor, body.chat, body.text, _address(request), _trying(public_id, body),
                                    [f.model_dump() for f in body.files], body.page))


async def _voice_on(project: Project, r) -> bool:
    return settings_for(await r.workspace_settings(project.workspace_id), "").voice


async def _need_voice(project: Project, r) -> None:
    if not await _voice_on(project, r):
        raise KohdaError(403, "voice_off", "Voice is turned off here. Please type instead.")


@router.post("/visit/{public_id}/transcribe", summary="What a visitor said (Gemini)")
async def transcribe(public_id: str, audio: UploadFile, request: Request, r: Repo, origin: Annotated[str, Form(max_length=300)],
                     visitor: Annotated[str, Form(pattern=r"^[\w-]{16,64}$")], language: Annotated[str, Form(max_length=8)] = "auto",
                     pass_: Annotated[str | None, Form(alias="pass", max_length=200)] = None) -> dict[str, str]:
    body = OpenBody.model_validate({"origin": origin, "visitor": visitor, "pass": pass_})
    site, project = await _open(public_id, body)
    await _need_voice(project, r)
    mime = (audio.content_type or "").split(";")[0].strip().lower()
    if mime not in AUDIO:
        raise KohdaError(415, "unsupported", "That recording format isn't supported.")
    data = await audio.read(extras.MAX_AUDIO + 1)
    if len(data) > extras.MAX_AUDIO:
        raise KohdaError(413, "too_big", "That recording is too long. Say it in shorter pieces.")
    if len(data) < 1000:
        return {"text": ""}  # a click, not speech
    mime = "audio/wav" if mime in {"audio/x-wav", "audio/wave"} else mime
    return {"text": await visitors.transcribe(site, visitor, data, mime, language, _address(request), _trying(public_id, body))}


@router.post("/visit/{public_id}/speak", summary="The chat's last answer read aloud (ElevenLabs), as MP3")
async def speak(public_id: str, body: SpeakBody, request: Request, r: Repo) -> Response:
    site, project = await _open(public_id, body)
    await _need_voice(project, r)
    return Response(await visitors.speak(site, body.visitor, body.chat, _address(request), _trying(public_id, body)),
                    media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.post("/visit/{public_id}/hello", summary="The greeting read aloud (ElevenLabs), as MP3")
async def hello(public_id: str, body: OpenBody, r: Repo) -> Response:
    site, project = await _open(public_id, body)
    await _need_voice(project, r)
    text = extras.spoken(greeting.of(site, visitors.name_for(site, project))["text"])
    return Response(await extras.hello(project.id, text), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.post("/visit/{public_id}/send", summary="A visitor sends the team a message")
async def send(public_id: str, body: SendBody, request: Request) -> dict:
    site, _ = await _open(public_id, body)
    return _chat(await visitors.send(site, body.visitor, body.chat, body.name, body.email, body.message, _address(request)))


# ---------------------------------------------------------------- settings

BASE = "/workspaces/{workspace_id}/projects/{project_id}/visitors"


class SaveBody(BaseModel):
    enabled: bool
    origins: list[Origin] = Field(default_factory=list, max_length=20)
    notes: Annotated[str, StringConstraints(max_length=8000)] = ""
    contactUrl: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    perVisitor: int = Field(default=15, ge=1, le=200)
    perDay: int = Field(default=300, ge=1, le=10_000)
    dismiss: list[str] = Field(default_factory=list, max_length=20)


async def _view(project: Project, site: Site, manages: bool) -> dict:
    from kohda.coding import service as desk

    base = settings().web_url.rstrip("/")
    task = await desk.repo().get(project.id, site.install_task_id) if site.install_task_id and desk._repo else None
    return {
        "enabled": site.enabled, "publicId": site.public_id, "origins": site.origins, "waitingOrigins": site.waiting_origins,
        "notes": site.notes, "contactUrl": site.contact_url, "perVisitor": site.per_visitor, "perDay": site.per_day,
        "inquiryUrl": (site.inquiry or {}).get("url", ""), "usedToday": await visitors.repo().used(project.id, "site"),
        "pages": [{"url": visitors.page_url(p["url"], site.origins[0] if site.origins else ""), "title": p["title"]} for p in site.pages],
        "fromCode": bool(site.pages and site.pages[0].get("code")), "name": visitors.name_for(site, project), "tryPass": visitors.make_pass(site), "pagesAt": site.pages_at.isoformat() if site.pages_at else None,
        "pagesError": site.pages_error,
        "scriptTag": f'<script src="{base}/kohda-panel.js" data-visitors="{site.public_id}" defer></script>',
        "install": {"taskId": task.id, "number": task.number, "status": task.status, "prUrl": task.pr_url} if task else None,
        "missing": await projects.chat_missing(project, task),
        "messages": [{"id": m.id, "name": m.name, "email": m.email, "message": m.message, "delivered": m.delivered, "error": m.error,
                      "createdAt": m.created_at.isoformat() if m.created_at else None}
                     for m in await visitors.repo().messages(project.id)] if manages else [],
    }


async def _site(workspace_id: str, project_id: str, me, r, manage: bool = True) -> tuple[Project, Site]:
    project = await _project(workspace_id, project_id, me, r, manage=manage)
    return project, await visitors.repo().site(project.id) or await visitors.repo().create(project.id)


@router.get(BASE)
async def read(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    project, site = await _site(workspace_id, project_id, me, r, manage=False)
    return await _view(project, site, (await member_of(workspace_id, me, r)).role in ("owner", "admin"))


@router.put(BASE)
async def save(workspace_id: str, project_id: str, body: SaveBody, me: Me, r: Repo) -> dict:
    project, site = await _site(workspace_id, project_id, me, r)
    origins = list(dict.fromkeys(_origin(o) for o in body.origins if o))
    if bad := [o for o in origins if not ORIGIN.match(o)]:
        raise KohdaError(400, "bad_origin", f"{bad[0]} isn't an address like https://www.example.com.")
    if body.enabled and not origins:
        raise KohdaError(400, "origins_required", "Add the website's address before switching the chat on.")
    if body.contactUrl and not body.contactUrl.startswith(("https://", "http://")):
        raise KohdaError(400, "bad_contact", "The contact page is a full address, like https://www.example.com/contact.")
    moved = origins != site.origins
    site.enabled, site.origins, site.notes, site.contact_url = body.enabled, origins, body.notes, body.contactUrl
    site.per_visitor, site.per_day = body.perVisitor, body.perDay
    dismissed = {_origin(o) for o in body.dismiss}
    site.waiting_origins = [o for o in site.waiting_origins if o not in origins and o not in dismissed]
    await visitors.repo().save(site)
    if origins and (moved or not site.pages):
        visitors.refresh(site)
    return await _view(project, site, True)


@router.post(f"{BASE}/read", summary="Read the website again now")
async def read_again(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    project, site = await _site(workspace_id, project_id, me, r)
    if not site.origins:
        raise KohdaError(400, "origins_required", "Add the website's address first.")
    await asyncio.wait({visitors.refresh(site)}, timeout=55)
    return await _view(project, await visitors.repo().site(project.id) or site, True)


@router.post(f"{BASE}/install", status_code=201, summary="Add to the public website: a coding task adds the chat; merging it switches it on")
async def install(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    from kohda.coding import service as desk

    project, site = await _site(workspace_id, project_id, me, r)
    if site.install_task_id:
        running = await desk.repo().get(project.id, site.install_task_id)
        if running and running.status in ("planning", "plan_ready", "building", "ready"):
            raise KohdaError(409, "install_running", f"Task #{running.number} is already adding it.")
    ws = await member_of(workspace_id, me, r)
    task = await desk.create(ws.id, project, desk.caller_for(ws.id, me.id, ws.role), me.id, visitors.INSTALL_TITLE,
                             visitors.install_request(site, settings().web_url.rstrip("/")), None, plan=False)
    site.install_task_id = task.id
    await visitors.repo().save(site)
    return await _view(project, site, True)


@router.post(f"{BASE}/messages/{{message_id}}/retry", summary="Hand a visitor's message to the app again")
async def retry(workspace_id: str, project_id: str, message_id: str, me: Me, r: Repo) -> dict:
    project, site = await _site(workspace_id, project_id, me, r)
    m = await visitors.repo().message(project.id, message_id)
    if not m:
        raise KohdaError(404, "not_found", "No such message.")
    if not m.delivered:
        await visitors.deliver(site, m)
    return await _view(project, site, True)


@router.delete(f"{BASE}/messages/{{message_id}}", summary="Delete a visitor's message from Kohda")
async def delete(workspace_id: str, project_id: str, message_id: str, me: Me, r: Repo) -> dict:
    project, site = await _site(workspace_id, project_id, me, r)
    await visitors.repo().delete_message(project.id, message_id)
    return await _view(project, site, True)
