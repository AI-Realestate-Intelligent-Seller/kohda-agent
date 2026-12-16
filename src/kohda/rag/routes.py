"""RAG routes. All behind the service key and the Node-verified caller (main.py), like every other Kohda route.

Each person (their own memories only):
  GET    /memories                      PATCH /memories/{id} {content, type?}     DELETE /memories/{id}   DELETE /memories
  POST   /feedback {threadId, messageId?, rating: 1|-1, comment?}
Admins (Coding desk): POST /rag/technical-context {query}  → indexed code and docs as hints (verify in the working tree)
Staff: POST /rag/events {entityType, entityId?, event}       → queue a re-sync of the affected Hub source
Admins, the Knowledge admin page (/admin/rag/…):
  GET status · GET sources · POST sources/{id}/sync {dryRun, full}
  GET documents · POST documents/upload · DELETE documents/{id}
Everything an admin sees is limited to their organization (RAG_ORGANIZATION_ID). Knowledge bases, single-document
re-index, jobs, retrieval logs and test searches are done with the kohda-rag command line (rag/cli.py) instead.
"""


import base64
import binascii
import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..api import Caller
from ..service import KohdaError
from ..skills import agent
from .config import rag_settings
from .runtime import Rag, rag, status
from .store import Filters

MAX_UPLOAD = 8 * 1024 * 1024
SOURCE_OF_EVENT = {"cma_report": "hub_cma", "listing_event": "hub_listing_events", "listing": "hub_listing_events",
                   "listing_plan": "hub_listing_plans", "email_template": "hub_email_templates"}


def need() -> Rag:
    r = rag()
    if not r:
        raise KohdaError(503, "rag_off", f"Knowledge search is off ({status()['reason']}).")
    return r


def _iso(row: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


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


def router(caller: Any, admin: Any, staff: Any) -> APIRouter:
    r = APIRouter()
    Who = Annotated[Caller, Depends(caller)]
    Admin = Annotated[Caller, Depends(admin)]
    Staff = Annotated[Caller, Depends(staff)]

    # ---------------------------------------------------------------- the person's own memories

    @r.get("/memories", tags=['Memories'], summary="List the person's memories")
    async def memories(c: Who):
        x = need()
        if not rag_settings().memory_enabled:
            raise KohdaError(404, "memory_off", "Long-term memory isn't on.")
        return {"items": [_iso(m) for m in await x.memories.list(x.scope(c))]}

    @r.patch("/memories/{memory_id}", tags=['Memories'], summary='Edit a memory')
    async def fix_memory(memory_id: str, body: MemoryBody, c: Who):
        x = need()
        if not await x.memories.update(x.scope(c), memory_id, body.content, body.type):
            raise KohdaError(404, "not_found", "No such note (or it can't be saved: no passwords, keys or card numbers).")
        return {"ok": True}

    @r.delete("/memories/{memory_id}", tags=['Memories'], summary='Forget a memory')
    async def forget_memory(memory_id: str, c: Who):
        x = need()
        if not await x.memories.forget(x.scope(c), memory_id):
            raise KohdaError(404, "not_found", "No such note.")
        return {"ok": True}

    @r.delete("/memories", tags=['Memories'], summary="Forget all of the person's memories")
    async def forget_all(c: Who):
        x = need()
        return {"deleted": await x.memories.forget_all(x.scope(c))}

    @r.post("/feedback", tags=['Feedback'], summary='Rate an answer')
    async def feedback(body: FeedbackBody, c: Who):
        x = need()
        await x.store._all(
            f"insert into {x.names.t('feedback')} (organization_id, user_id, thread_id, message_id, rating, comment) values (%s, %s, %s, %s, %s, %s)",
            x.scope(c).organization_id, c.id, body.threadId, body.messageId, body.rating, body.comment)
        return {"ok": True}

    # ---------------------------------------------------------------- Coding desk and Hub events

    @r.post("/rag/technical-context", tags=['Knowledge: integrations'], summary='Code and doc hints for the Coding desk (admins)')
    async def technical(body: QueryBody, c: Admin):
        x = need()
        scope = x.scope(c)
        if not scope.technical:
            return {"context": "", "sources": [], "note": "Technical index is off."}
        res = await x.retriever.search(scope, body.query, filters=Filters(category="technical"), strategy="technical", app=agent().app)
        files: dict[str, dict] = {}
        for h in res.hits:  # paths and symbols only: the coding agent reads the real files itself
            meta = h.row["doc_metadata"] or {}
            f = files.setdefault(meta.get("path") or h.row["title"], {"path": meta.get("path") or h.row["title"], "revision": meta.get("revision"),
                                                                       "module": meta.get("module"), "symbols": []})
            if h.row["section_title"] and h.row["section_title"] not in f["symbols"]:
                f["symbols"].append(h.row["section_title"])
        return {"files": list(files.values()), "durationMs": res.duration_ms, "error": res.error}

    @r.post("/rag/events", tags=['Knowledge: integrations'], summary='Hub change event → queue a re-sync (staff)')
    async def event(body: EventBody, c: Staff):
        x = need()
        org = x.scope(c).organization_id
        stype = SOURCE_OF_EVENT[body.entityType]
        src = next((s for s in await x.store.sources(org) if s["source_type"] == stype), None)
        if not src:
            return {"queued": None}
        # A delete or access change is enforced at once by the live checks; the sync tidies the index.
        job = await x.store.add_job(org, "sync_source", source_id=src["id"], created_by=f"event:{body.entityType}:{body.event}")
        if x.worker:
            x.worker.wake.set()
        return {"queued": job}

    # ---------------------------------------------------------------- admin: Knowledge page

    @r.get("/admin/rag/status", tags=["Knowledge admin"], summary='Index status, stats and settings')
    async def rag_status(_: Admin, days: Annotated[int, Query(ge=1, le=365)] = 30):
        x = rag()
        return {**status(), "stats": _iso(await x.store.stats(rag_settings().organization_id, days)) if x else None,
                "settings": {k: getattr(rag_settings(), k) for k in ("vector_top_k", "keyword_top_k", "final_top_k", "max_context_tokens",
                                                                      "min_similarity", "chunk_size", "chunk_overlap", "sync_interval_minutes",
                                                                      "max_retrieval_iterations", "retrieval_timeout_ms", "organization_id")}}

    @r.get("/admin/rag/sources", tags=["Knowledge admin"], summary='List sources')
    async def sources(_: Admin):
        x = need()
        return {"items": [_iso(s) for s in await x.store.sources(rag_settings().organization_id)],
                "syncIntervalMinutes": rag_settings().sync_interval_minutes, "autoIndex": rag_settings().auto_index_enabled}

    @r.post("/admin/rag/sources/{source_id}/sync", tags=["Knowledge admin"], summary='Sync a source now')
    async def sync(source_id: str, body: SyncBody, c: Admin):
        x = need()
        org = rag_settings().organization_id
        src = await x.store.source(org, source_id)
        if not src:
            raise KohdaError(404, "not_found", "No such source.")
        if src["source_type"] == "code" and not rag_settings().technical_index_enabled:
            raise KohdaError(409, "technical_off", "Set RAG_TECHNICAL_INDEX_ENABLED=true to index source code.")
        job = await x.store.add_job(org, "reindex_source" if body.full else "sync_source", source_id=source_id,
                                    dry_run=body.dryRun, created_by=c.email)
        if x.worker:
            x.worker.wake.set()
        return {"job": job}

    @r.get("/admin/rag/documents", tags=["Knowledge admin"], summary='List documents')
    async def documents(_: Admin, source: str | None = None, status_: Annotated[str | None, Query(alias="status")] = None,
                        q: Annotated[str | None, Query(max_length=200)] = None, offset: Annotated[int, Query(ge=0)] = 0):
        x = need()
        return {"items": [_iso(d) for d in await x.store.documents(rag_settings().organization_id, source_id=source, status=status_, q=q, offset=offset)]}

    @r.delete("/admin/rag/documents/{doc_id}", tags=["Knowledge admin"], summary='Delete a document')
    async def remove(doc_id: str, _: Admin):
        x = need()
        if not await x.store.delete_document(rag_settings().organization_id, doc_id):
            raise KohdaError(404, "not_found", "No such document.")
        return {"ok": True}

    @r.post("/admin/rag/documents/upload", tags=["Knowledge admin"], summary='Upload a document (md, txt, pdf; base64)')
    async def upload(body: UploadBody, c: Admin):
        x = need()
        try:
            data = base64.b64decode(body.contentBase64, validate=True)
        except (binascii.Error, ValueError) as error:
            raise KohdaError(400, "bad_request", "The file couldn't be read.") from error
        if len(data) > MAX_UPLOAD:
            raise KohdaError(413, "too_large", "Files up to 8 MB.")
        if body.filename.lower().endswith(".pdf") and not data.startswith(b"%PDF"):
            raise KohdaError(400, "bad_request", "That isn't a PDF.")
        try:
            out = await x.indexer.ingest_upload(rag_settings().organization_id, title=body.title, filename=body.filename, data=data,
                                                mime=body.mimeType, visibility=body.visibility, created_by=c.email)
        except Exception as error:  # a malformed PDF and the like
            raise KohdaError(400, "bad_document", f"The document couldn't be indexed: {error.__class__.__name__}.") from error
        if out.status == "failed":
            raise KohdaError(502, "index_failed", f"Indexing failed: {out.error}")
        return {"document": out.document_id, "status": out.status, "chunks": out.chunks, "embeddingTokens": out.tokens}

    return r


def safe_filename(name: str) -> str:
    return re.sub(r"[^\w.-]+", "-", name)[:150]
