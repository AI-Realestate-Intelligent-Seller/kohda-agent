"""What Kohda remembers about the person (their own notes only), and rating an answer. Need RAG.

GET /memories · PATCH /memories/{id} {content, type?} · DELETE /memories/{id} · DELETE /memories
POST /feedback {threadId, messageId?, rating: 1|-1, comment?}
"""

from fastapi import APIRouter

from kohda.api.deps import RagOn, Who
from kohda.api.schemas import (
    MEMORY_OFF,
    NOT_FOUND,
    RAG_OFF,
    SIGNED_IN,
    FeedbackBody,
    MemoryBody,
    iso_row,
)
from kohda.api.tracing import TracedRoute
from kohda.core.errors import KohdaError
from kohda.rag.config import rag_settings

router = APIRouter(route_class=TracedRoute)


@router.get("/memories", tags=["RAG · Memories"], summary="List the person's memories", responses={**SIGNED_IN, **RAG_OFF, **MEMORY_OFF})
async def memories(c: Who, x: RagOn):
    """The person's own long-term notes (RAG memory). Nobody sees anyone else's."""
    if not rag_settings().memory_enabled:
        raise KohdaError(404, "memory_off", "Long-term memory isn't on.")
    return {"items": [iso_row(m) for m in await x.memories.list(x.scope(c))]}


@router.patch("/memories/{memory_id}", tags=["RAG · Memories"], summary='Edit a memory', responses={**SIGNED_IN, **RAG_OFF, **NOT_FOUND})
async def fix_memory(memory_id: str, body: MemoryBody, c: Who, x: RagOn):
    """Edits one of the person's notes. Notes that look like passwords, keys or card numbers are refused (404)."""
    if not await x.memories.update(x.scope(c), memory_id, body.content, body.type):
        raise KohdaError(404, "not_found", "No such note (or it can't be saved: no passwords, keys or card numbers).")
    return {"ok": True}


@router.delete("/memories/{memory_id}", tags=["RAG · Memories"], summary='Forget a memory', responses={**SIGNED_IN, **RAG_OFF, **NOT_FOUND})
async def forget_memory(memory_id: str, c: Who, x: RagOn):
    """Forgets one of the person's notes."""
    if not await x.memories.forget(x.scope(c), memory_id):
        raise KohdaError(404, "not_found", "No such note.")
    return {"ok": True}


@router.delete("/memories", tags=["RAG · Memories"], summary="Forget all of the person's memories", responses={**SIGNED_IN, **RAG_OFF})
async def forget_all(c: Who, x: RagOn):
    """Forgets all of the person's notes. Returns how many."""
    return {"deleted": await x.memories.forget_all(x.scope(c))}


@router.post("/feedback", tags=["RAG · Feedback"], summary='Rate an answer', responses={**SIGNED_IN, **RAG_OFF})
async def feedback(body: FeedbackBody, c: Who, x: RagOn):
    """Thumbs up (1) or down (-1) on an answer, with an optional comment. Used to judge answer quality (`kohda-rag eval`)."""
    await x.store.add_feedback(x.scope(c).organization_id, c.id, body.threadId, body.messageId, body.rating, body.comment)
    return {"ok": True}
