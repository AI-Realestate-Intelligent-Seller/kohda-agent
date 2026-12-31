"""Request bodies, and iso_row for answers. Field names are camelCase: they are the Node backend's JSON as it sends it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Attachment(BaseModel):
    id: str = Field(min_length=1, max_length=160, pattern=r"^[\w:.-]+$")
    name: str = Field(min_length=1, max_length=180)
    mimeType: str = Field(min_length=3, max_length=100, pattern=r"^[\w.+-]+/[\w.+-]+$")
    size: int | None = Field(default=None, ge=0)


class AskBody(BaseModel):
    text: str = Field(min_length=1)  # as long as they like: only the model itself has a limit (graph/model.py too_long)
    threadId: str | None = Field(default=None, max_length=64)
    projectId: str | None = Field(default=None, max_length=64)  # standalone Kohda: a new chat about this project
    agentId: str | None = Field(default=None, max_length=64)  # standalone Kohda: a new chat with this agent
    attachments: list[Attachment] = Field(default_factory=list, max_length=10)
    editId: str | None = Field(default=None, max_length=80)  # replaces this question (and what came after it) in threadId


class MemoryBody(BaseModel):
    content: str = Field(min_length=1, max_length=300)
    type: Literal["note", "preference", "decision", "style", "workflow"] | None = None


class FeedbackBody(BaseModel):
    threadId: str = Field(max_length=64)
    messageId: str | None = Field(default=None, max_length=80)
    rating: Literal[1, -1]
    comment: str | None = Field(default=None, max_length=2000)


class QueryBody(BaseModel):
    query: str = Field(min_length=2, max_length=2000)


class EventBody(BaseModel):
    entityType: Literal["cma_report", "listing_event", "listing", "listing_plan", "email_template"]
    entityId: str | None = Field(default=None, max_length=80)
    event: Literal["created", "updated", "deleted", "access_changed"] = "updated"


class SyncBody(BaseModel):
    dryRun: bool = False
    full: bool = False


class UploadBody(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    filename: str = Field(min_length=1, max_length=200, pattern=r"^[^/\\]+\.(md|markdown|txt|pdf)$")
    mimeType: str = Field(max_length=100)
    contentBase64: str = Field(min_length=4)
    visibility: Literal["org", "staff", "admin"] = "org"


def iso_row(row: dict) -> dict:
    """A database row as JSON: dates and times become ISO strings."""
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


# ---------------------------------------------------------------- error answers, for the API reference


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable machine code, e.g. unauthorized, rag_off, daily_limit")
    message: str = Field(description="A sentence to show the person")
    details: object | None = None


class ErrorBody(BaseModel):
    """Every refusal has this shape (core/errors.py KohdaError → main.kohda_error)."""
    error: ErrorDetail


SIGNED_IN = {401: {"model": ErrorBody, "description": "Wrong or missing X-Kohda-Key, or a bad X-Kohda-User"}}
ADMINS = {**SIGNED_IN, 403: {"model": ErrorBody, "description": "Not an admin role (AGENT.md admin_roles)"}}
STAFF = {**SIGNED_IN, 403: {"model": ErrorBody, "description": "Not a staff role (AGENT.md staff_roles)"}}
RAG_OFF = {503: {"model": ErrorBody, "description": "RAG is off: code rag_off (RAG_ENABLED isn't true, no database, or bad RAG settings; "
                                                    "GET /admin/rag/status says why)"}}
NOT_FOUND = {404: {"model": ErrorBody, "description": "No such item for this person (not_found)"}}
MEMORY_OFF = {404: {"model": ErrorBody, "description": "memory_off: long-term memory isn't on (RAG_MEMORY_ENABLED)"}}
ASK_ERRORS = {
    400: {"model": ErrorBody, "description": "bad_request: empty"},
    404: {"model": ErrorBody, "description": "not_found: threadId isn't one of the person's chats"},
    413: {"model": ErrorBody, "description": "too_long: more than the model can read at once"},
    409: {"model": ErrorBody, "description": "thread_full: the chat reached its question limit"},
    429: {"model": ErrorBody, "description": "daily_limit or chat_limit reached"},
    502: {"model": ErrorBody, "description": "Claude refused or failed (model_* codes)"},
    503: {"model": ErrorBody, "description": "assistant_off: no Anthropic key"},
}
