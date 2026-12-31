"""A chat's share link: a read-only copy of the chat as it was when the link was made or updated (chat/keep.py).

The person whose chat it is:
  GET, PUT {who: "workspace" | "anyone"}, DELETE /threads/{id}/share
Whoever opens the link (web app /share/{id}):
  GET /shared/{id} · GET /shared/{id}/files/{fileId}/content[?download=1]   only files Kohda made in that chat

"workspace": people signed in to Kohda who are in the chat's workspace. The link stops working when it is switched off,
the chat is deleted, or the person who shared it leaves the workspace."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from kohda.api.deps import Chat, Who
from kohda.api.tracing import TracedRoute
from kohda.cloud.models import User
from kohda.cloud.routes.uploads import file_response
from kohda.cloud.security import Repo, session_cookie
from kohda.cloud.tokens import hash_token
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.projects import service as projects

router = APIRouter(tags=["Shared chats"], route_class=TracedRoute)

PRIVATE = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}


class ShareBody(BaseModel):
    who: Literal["workspace", "anyone"]


def _view(share: dict | None) -> dict:
    return {"share": {"url": f"{settings().web_url.rstrip('/')}/share/{share['id']}", "who": share["who"],
                      "updatedAt": share["created_at"].isoformat()} if share else None}


@router.get("/threads/{thread_id}/share", summary="The chat's share link, if it has one")
async def read(thread_id: str, c: Who, svc: Chat) -> dict:
    return _view(await svc.shared_now(c, thread_id))


@router.put("/threads/{thread_id}/share", summary="Share the chat as it is now, or update what its link shows")
async def save(thread_id: str, body: ShareBody, c: Who, svc: Chat) -> dict:
    if c.panel_project and body.who == "workspace":  # an app's users have no Kohda sign-in to open it with
        raise KohdaError(400, "bad_request", "In this app, a chat can only be shared with anyone who has the link.")
    return _view(await svc.share(c, thread_id, body.who))


@router.delete("/threads/{thread_id}/share", summary="Switch the chat's share link off")
async def delete(thread_id: str, c: Who, svc: Chat) -> dict:
    await svc.unshare(c, thread_id)
    return _view(None)


async def _maybe(r: Repo, token: Annotated[str | None, Depends(session_cookie)] = None) -> User | None:
    user = await r.session_user(hash_token(token)) if token else None
    return None if user and user.panel_project else user


Viewer = Annotated[User | None, Depends(_maybe)]


async def _open(share_id: str, viewer: User | None, r: Repo, svc: Chat) -> dict:
    share = await svc.store.share(share_id)
    off = KohdaError(404, "share_off", "This link doesn't work any more.")
    if not share:
        raise off
    workspace_id, _, sharer = share["user_id"].partition(":")
    if share["project_id"]:  # shared from an app's chat
        pr = projects.repo()
        if not (pr and await pr.project(workspace_id, share["project_id"])):
            raise off
    elif not await r.workspace(workspace_id, sharer):
        raise off
    if share["who"] == "workspace":
        if not viewer:
            raise KohdaError(401, "unauthorized", "Sign in to open this chat.")
        if not await r.workspace(workspace_id, viewer.id):
            raise KohdaError(403, "team_only", "Only people in this chat's workspace can open it.")
    return share


@router.get("/shared/{share_id}", summary="A shared chat")
async def opened(share_id: str, viewer: Viewer, r: Repo, svc: Chat, response: Response) -> dict:
    share = await _open(share_id, viewer, r, svc)
    response.headers.update(PRIVATE)
    return {"title": share["title"], "sharedAt": share["created_at"].isoformat(), "messages": share["messages"]}


@router.get("/shared/{share_id}/files/{file_id}/content", summary="A file Kohda made in a shared chat")
async def content(share_id: str, file_id: str, viewer: Viewer, r: Repo, svc: Chat, download: bool = False):
    share = await _open(share_id, viewer, r, svc)
    shown = {f["id"] for m in share["messages"] if m["role"] == "assistant" for f in [*m["images"], *m["files"]]}
    found = await r.upload_data(file_id, *share["user_id"].split(":", 1)) if file_id in shown else None
    if not found:
        raise KohdaError(404, "not_found", "No such file.")
    answer = file_response(*found, download)
    answer.headers.update(PRIVATE)
    return answer
