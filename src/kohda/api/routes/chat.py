"""Asking Kohda. GET /status (the person's allowance) · POST /ask {text, threadId?, attachments?}.

/ask streams server-sent events when sent Accept: text/event-stream (streaming.py)."""

from fastapi import APIRouter, Request

from kohda.api.deps import Chat, Who
from kohda.api.schemas import ASK_ERRORS, SIGNED_IN, AskBody
from kohda.api.streaming import streamed, wants_stream
from kohda.api.tracing import TracedRoute

router = APIRouter(tags=["Chat"], route_class=TracedRoute)


@router.get("/status", summary="The person's allowance and what Kohda can do", responses=SIGNED_IN)
async def status(c: Who, svc: Chat):
    """Whether Kohda is set up (Anthropic key), its name, the person's daily question limit (0 = none) and how many they've asked today."""
    return await svc.status(c)


@router.post("/ask", summary="Ask Kohda (JSON, or a stream with Accept: text/event-stream)", responses={**SIGNED_IN, **ASK_ERRORS})
async def ask(body: AskBody, c: Who, svc: Chat, request: Request):
    """Ask a question in a new chat (no `threadId`) or an existing one. Returns the whole chat afterwards: messages, steps, buttons, and a Confirm card in `pending` when Kohda proposes a change.

With `editId` (a question's `id` in this chat) it replaces that question: the old one and everything after it leave the chat, and its files stay with the new one. Changes already made stay made.

With `Accept: text/event-stream` the answer streams: `start`, `steps`, `text` pieces, then `done` with the same chat.

**RAG** (when on) runs inside this route, with no extra call: the question may get Hub knowledge added before Claude sees it, Claude may use the `search_knowledge` tools, and the person's notes come from long-term memory."""
    files = [a.model_dump() for a in body.attachments]
    if wants_stream(request):
        return await streamed(lambda emit: svc.ask(c, body.text, body.threadId, files, emit, body.projectId, body.agentId, edit_id=body.editId))
    return await svc.ask(c, body.text, body.threadId, files, project_id=body.projectId, agent_id=body.agentId, edit_id=body.editId)
