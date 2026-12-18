"""Knowledge (RAG): integrations the Node backend calls, and the admin panel's Knowledge page.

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
from typing import Annotated

from fastapi import APIRouter, Query

from kohda.agent_folder.skills import agent
from kohda.api.deps import Admin, RagOn, Staff
from kohda.api.schemas import (
    ADMINS,
    NOT_FOUND,
    RAG_OFF,
    STAFF,
    ErrorBody,
    EventBody,
    QueryBody,
    SyncBody,
    UploadBody,
    iso_row,
)
from kohda.api.tracing import TracedRoute
from kohda.core.errors import KohdaError
from kohda.rag.config import rag_settings
from kohda.rag.runtime import rag, status
from kohda.rag.store import Filters

MAX_UPLOAD = 8 * 1024 * 1024
SOURCE_OF_EVENT = {"cma_report": "hub_cma", "listing_event": "hub_listing_events", "listing": "hub_listing_events",
                   "listing_plan": "hub_listing_plans", "email_template": "hub_email_templates"}

router = APIRouter(route_class=TracedRoute)


@router.post("/rag/technical-context", tags=["RAG · Integrations"], summary='Code and doc hints for the Coding desk (admins)', responses={**ADMINS, **RAG_OFF})
async def technical(body: QueryBody, c: Admin, x: RagOn):
    """Called by the Node backend for the Coding desk: the files and symbols from the indexed code and docs that match `query`. Paths only, never code: the coding agent reads the real files. `note` says when the technical index is off."""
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


@router.post("/rag/events", tags=["RAG · Integrations"], summary='Hub change event → queue a re-sync (staff)', responses={**STAFF, **RAG_OFF})
async def event(body: EventBody, c: Staff, x: RagOn):
    """Called by the Node backend when a Hub record changes (`cma_report`, `listing`, `listing_event`, `listing_plan`, `email_template`): queues a re-sync of that source. `queued` is null when that source isn't set up."""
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


@router.get("/admin/rag/status", tags=["RAG · Knowledge admin"], summary='Index status, stats and settings', responses=ADMINS)
async def rag_status(_: Admin, days: Annotated[int, Query(ge=1, le=365)] = 30):
    """Works even when RAG is off: `enabled` and `reason` say whether it's on and why not, plus index stats over `days` and the retrieval settings."""
    x = rag()
    return {**status(), "stats": iso_row(await x.store.stats(rag_settings().organization_id, days)) if x else None,
            "settings": {k: getattr(rag_settings(), k) for k in ("vector_top_k", "keyword_top_k", "final_top_k", "max_context_tokens",
                                                                  "min_similarity", "chunk_size", "chunk_overlap", "sync_interval_minutes",
                                                                  "max_retrieval_iterations", "retrieval_timeout_ms", "organization_id")}}


@router.get("/admin/rag/sources", tags=["RAG · Knowledge admin"], summary='List sources', responses={**ADMINS, **RAG_OFF})
async def sources(_: Admin, x: RagOn):
    """The knowledge sources (agent folder, Hub tables, uploads, code), with their last sync."""
    return {"items": [iso_row(s) for s in await x.store.sources(rag_settings().organization_id)],
            "syncIntervalMinutes": rag_settings().sync_interval_minutes, "autoIndex": rag_settings().auto_index_enabled}


@router.post("/admin/rag/sources/{source_id}/sync", tags=["RAG · Knowledge admin"], summary='Sync a source now', responses={**ADMINS, **RAG_OFF, **NOT_FOUND, 409: {'model': ErrorBody, 'description': 'technical_off: code indexing is off'}})
async def sync(source_id: str, body: SyncBody, c: Admin, x: RagOn):
    """Queues a sync of one source (`full: true` re-indexes everything; `dryRun: true` only reports). The background worker runs it."""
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


@router.get("/admin/rag/documents", tags=["RAG · Knowledge admin"], summary='List documents', responses={**ADMINS, **RAG_OFF})
async def documents(_: Admin, x: RagOn, source: str | None = None, status_: Annotated[str | None, Query(alias="status")] = None,
                    q: Annotated[str | None, Query(max_length=200)] = None, offset: Annotated[int, Query(ge=0)] = 0):
    """Indexed documents, filtered by `source`, `status` or a title search `q`, 50 at a time from `offset`."""
    return {"items": [iso_row(d) for d in await x.store.documents(rag_settings().organization_id, source_id=source, status=status_, q=q, offset=offset)]}


@router.delete("/admin/rag/documents/{doc_id}", tags=["RAG · Knowledge admin"], summary='Delete a document', responses={**ADMINS, **RAG_OFF, **NOT_FOUND})
async def remove(doc_id: str, _: Admin, x: RagOn):
    """Removes a document and its passages from the index."""
    if not await x.store.delete_document(rag_settings().organization_id, doc_id):
        raise KohdaError(404, "not_found", "No such document.")
    return {"ok": True}


@router.post("/admin/rag/documents/upload", tags=["RAG · Knowledge admin"], summary='Upload a document (md, txt, pdf; base64)', responses={**ADMINS, **RAG_OFF, 413: {'model': ErrorBody, 'description': 'Over 8 MB'}})
async def upload(body: UploadBody, c: Admin, x: RagOn):
    """Adds a Markdown, text or PDF file (base64, up to 8 MB) to the knowledge index, visible to `visibility`. Returns its id, status and passage count."""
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
