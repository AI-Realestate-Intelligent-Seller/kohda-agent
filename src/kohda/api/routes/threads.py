"""The person's own conversations: list, read, bookmark, archive, download, delete, and Confirm / Cancel a proposed change.

GET /threads[?archived=true] · GET /threads/bookmarks (answers) · PATCH /threads/{id} · PUT /threads/{id}/messages/{mid}/bookmark
GET /threads/{id}/download · GET /threads/{id} · DELETE /threads/{id} · POST /threads/{id}/confirm (can stream) · POST /threads/{id}/cancel
POST /threads/{id}/stop (the answer being written now)"""

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from kohda.api.deps import Chat, Who
from kohda.api.schemas import NOT_FOUND, SIGNED_IN, ErrorBody
from kohda.api.streaming import streamed, wants_stream
from kohda.api.tracing import TracedRoute

router = APIRouter(prefix="/threads", tags=["Threads"], route_class=TracedRoute)


@router.get("", summary="List the person's conversations", responses=SIGNED_IN)
async def threads(c: Who, svc: Chat, archived: bool = False):
    """The person's own chats, newest first: `id`, `title`, `updatedAt`, `bookmarked`, `archived`. Archived ones only with `archived=true`."""
    return await svc.list_threads(c, archived)


@router.get("/bookmarks", summary="The answers the person bookmarked, newest first", responses=SIGNED_IN)
async def bookmarks(c: Who, svc: Chat):
    """`[{threadId, id, text, title}]`: `id` is the answer's `id` in its chat, `text` its first words."""
    return await svc.marked_answers(c)


@router.get("/{thread_id}", summary="Read one conversation", responses={**SIGNED_IN, **NOT_FOUND})
async def thread(thread_id: str, c: Who, svc: Chat):
    """One chat as the app shows it: messages, steps, buttons and any change waiting in `pending`."""
    return await svc.thread(c, thread_id)


class KeepBody(BaseModel):
    bookmarked: bool | None = None
    archived: bool | None = None


@router.patch("/{thread_id}", summary="Bookmark or archive a conversation", responses={**SIGNED_IN, **NOT_FOUND})
async def keep(thread_id: str, body: KeepBody, c: Who, svc: Chat):
    """Returns the chat as in the list."""
    return await svc.keep(c, thread_id, body.bookmarked, body.archived)


class MarkBody(BaseModel):
    on: bool


@router.put("/{thread_id}/messages/{message_id}/bookmark", summary="Bookmark an answer", responses={**SIGNED_IN, **NOT_FOUND})
async def mark(thread_id: str, message_id: str, body: MarkBody, c: Who, svc: Chat):
    return await svc.mark(c, thread_id, message_id, body.on)


@router.get("/{thread_id}/download", summary="The conversation as a ZIP: a text file and its files", responses={**SIGNED_IN, **NOT_FOUND})
async def download(thread_id: str, c: Who, svc: Chat):
    path, name, done = await svc.download(c, thread_id)
    return FileResponse(path, media_type="application/zip", filename=name, background=done, headers={"Cache-Control": "no-store"})


@router.delete("/{thread_id}", summary="Delete a conversation", responses={**SIGNED_IN, **NOT_FOUND})
async def delete_thread(thread_id: str, c: Who, svc: Chat, request: Request):
    """Deletes the chat, its saved graph state, its images at Anthropic and (with RAG) its summary. A change still waiting for Confirm is cancelled."""
    return await svc.delete(c, thread_id, request.app.state.checkpointer)


class ConfirmBody(BaseModel):
    results: dict[str, dict] = {}  # action id → {status, body} (or {status: 0, error}) from the app's page


@router.post("/{thread_id}/confirm", summary="Confirm the proposed change (can stream)", responses={**SIGNED_IN, **NOT_FOUND, 409: {'model': ErrorBody, 'description': 'nothing_pending: no change is waiting'}})
async def confirm(thread_id: str, c: Who, svc: Chat, request: Request, body: ConfirmBody | None = None):
    """Runs the change(s) Kohda proposed in this chat, as the person, then lets Kohda finish its answer. Streams like `/ask` with `Accept: text/event-stream`.

In an app's chat panel, the app's page runs the calls itself (with the person's own session) and sends their answers in `results`, by action id."""
    results = body.results if body else {}
    if wants_stream(request):
        return await streamed(lambda emit: svc.confirm(c, thread_id, emit, results))
    return await svc.confirm(c, thread_id, results=results)


@router.post("/{thread_id}/stop", summary="Stop the answer being written", responses={**SIGNED_IN, **NOT_FOUND})
async def stop(thread_id: str, c: Who, svc: Chat):
    """Stops the streamed answer running in this chat: its stream then ends as usual, with what was written so far. A change the person already confirmed runs to its end first. `stopping` is false when nothing was running."""
    return await svc.stop(c, thread_id)


@router.post("/{thread_id}/cancel", summary="Cancel the proposed change", responses={**SIGNED_IN, **NOT_FOUND})
async def cancel(thread_id: str, c: Who, svc: Chat):
    """Drops the change waiting for Confirm; nothing is changed in the app."""
    return await svc.cancel(c, thread_id)
