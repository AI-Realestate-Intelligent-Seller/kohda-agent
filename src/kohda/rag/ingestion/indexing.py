"""The ingestion pipeline and the background jobs that run it.

For each document a source yields:
  1. normalize the text and compute its hash (text + title + type + the metadata the chunk headers use)
  2. unchanged hash and same index settings (model, dimensions, chunk size, overlap)? Only access/title are refreshed.
  3. otherwise chunk it, add each chunk's context header, and look for embeddings already made for the same text with
     the same model (reused, never re-bought); embed only the rest, in batches
  4. publish the new version atomically (store.publish); a failure leaves the previous version searchable
Then records gone from the source are retired (out of search at once).

Jobs live in ai.sync_jobs and are run by a loop inside Kohda (no extra queue service). Several Kohda instances can run
it: a job is claimed with FOR UPDATE SKIP LOCKED. A backfill saves its cursor as it goes, so a restart resumes it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from kohda.rag.config import rag_settings
from kohda.rag.embeddings import EmbeddingError, content_hash, embedder
from kohda.rag.ingestion.chunking import chunk, contextual, normalize
from kohda.rag.ingestion.sources import (
    BUILTIN,
    CONNECTORS,
    FILE_SOURCES,
    SourceDoc,
    current_ids,
    pdf_pages,
    redact,
)
from kohda.rag.store import RagStore

log = logging.getLogger("kohda.rag")
CHUNKER_VERSION = "c1"
HEADER_KEYS = ("module", "property", "mls_number", "report_version", "path", "revision", "date")


@dataclass
class Outcome:
    status: str  # created | updated | unchanged | access | failed | skipped | would_index
    document_id: str | None = None
    chunks: int = 0
    tokens: int = 0
    reused: int = 0
    error: str | None = None


@dataclass
class Counts:
    processed: int = 0
    skipped: int = 0
    chunks: int = 0
    tokens: int = 0
    retired: int = 0
    errors: list[dict] = field(default_factory=list)
    plan: list[dict] = field(default_factory=list)  # dry run: what would happen


class Indexer:
    def __init__(self, store: RagStore, pool: Any, provider: Any = "default"):
        self.store, self.pool = store, pool
        self.provider = embedder() if provider == "default" else provider

    def index_config(self) -> str:
        s = rag_settings()
        model = f"{self.provider.model}:{self.provider.dimensions}" if self.provider else "keyword-only"
        return f"{model}:{s.chunk_size}:{s.chunk_overlap}:{CHUNKER_VERSION}"

    @staticmethod
    def hash_of(doc: SourceDoc, text: str) -> str:
        header = {k: doc.metadata.get(k) for k in HEADER_KEYS if doc.metadata.get(k) is not None}
        return content_hash(json.dumps([doc.title, doc.document_type, header, text], sort_keys=True, default=str))

    async def ingest(self, org: str, source_id: str, doc: SourceDoc, *, dry_run: bool = False, force: bool = False) -> Outcome:
        s = rag_settings()
        text = normalize(doc.text)
        if not text:
            if not dry_run:
                await self.store.retire(source_id, [doc.identifier])
            return Outcome("skipped", error="no text")
        h = self.hash_of(doc, text)
        cfg = self.index_config()
        existing = await self.store.document_by_identity(source_id, doc.identifier)
        same = existing and existing["content_hash"] == h and existing["index_config"] == cfg and existing["status"] == "indexed" \
            and existing["deleted_at"] is None and not force
        if same:
            perms = sorted((p["principal_type"], p["principal_id"]) for p in await self.store.permissions(existing["id"]))
            if existing["visibility"] != doc.visibility or perms != sorted(doc.permissions) or existing["title"] != doc.title:
                if not dry_run:
                    await self.store.touch_document(existing["id"], {**doc.metadata}, doc.visibility, doc.permissions, doc.title)
                return Outcome("access", existing["id"])
            return Outcome("unchanged", existing["id"])
        pieces = chunk(text, doc.document_type, s.chunk_size, s.chunk_overlap, doc.pages)
        meta_doc = {"title": doc.title, "document_type": doc.document_type, "metadata": doc.metadata}
        ctx = [contextual(meta_doc, c) for c in pieces]
        hashes = [content_hash(t) for t in ctx]
        if dry_run:
            return Outcome("would_index", existing["id"] if existing else None, len(pieces))
        tokens = reused = 0
        vectors: dict[str, list[float]] = {}
        model = dims = None
        try:
            if self.provider:
                model, dims = self.provider.model, self.provider.dimensions
                vectors = await self.store.reusable_embeddings(hashes, model, dims)
                reused = sum(1 for x in hashes if x in vectors)
                todo = list(dict.fromkeys(hsh for hsh in hashes if hsh not in vectors))
                if todo:
                    by_hash = {hsh: t for hsh, t in zip(hashes, ctx, strict=True)}
                    out = await self.provider.embed_documents([by_hash[x] for x in todo])
                    tokens = out.tokens
                    vectors.update(zip(todo, out.vectors, strict=True))
            doc_id, _ = await self.store.publish(
                org=org, source_id=source_id, identifier=doc.identifier, title=doc.title, document_type=doc.document_type,
                content=text, content_hash=h, index_config=cfg, metadata={**doc.metadata, "chunker": CHUNKER_VERSION},
                visibility=doc.visibility, source_url=doc.source_url, entity_type=doc.entity_type, entity_id=doc.entity_id,
                chunks=[(c, t, hsh, vectors.get(hsh)) for c, t, hsh in zip(pieces, ctx, hashes, strict=True)],
                model=model, dims=dims, permissions=doc.permissions)
        except (EmbeddingError, ValueError) as error:
            await self.store.mark_failed(source_id, doc.identifier, org, doc.title, doc.document_type, str(error))
            return Outcome("failed", existing["id"] if existing else None, error=str(error), tokens=tokens)
        return Outcome("updated" if existing and existing["active_version"] else "created", doc_id, len(pieces), tokens, reused)

    async def sync_source(self, org: str, source: dict, *, dry_run: bool = False, full: bool = False, cursor: str | None = None,
                          save_cursor: Any = None) -> Counts:
        counts = Counts()
        connector = CONNECTORS.get(source["source_type"])
        if connector is None:
            return counts  # uploads have nothing to re-read
        cfg: dict[str, Any] = {"pool": self.pool, **(source.get("configuration") or {})}
        incremental = not full and source["source_type"] not in FILE_SOURCES and source.get("last_successful_sync_at")
        if incremental:
            cfg["since"] = source["last_successful_sync_at"] - timedelta(minutes=5)  # clock skew between writers
        seen: set[str] = set()
        started = datetime.now(UTC)
        if not dry_run:
            await self.store.set_source(source["id"], status="syncing", last_synced_at=started)
        docs: list[SourceDoc] = []
        async for d in connector(cfg):
            docs.append(d)
        docs.sort(key=lambda d: d.identifier)
        sem = asyncio.Semaphore(4)

        async def one(d: SourceDoc) -> tuple[SourceDoc, Outcome]:
            async with sem:
                return d, await self.ingest(org, source["id"], d, dry_run=dry_run)

        batch = 20
        for i in range(0, len(docs), batch):
            group = [d for d in docs[i:i + batch]]
            for d in group:
                seen.add(d.identifier)
            group = [d for d in group if cursor is None or d.identifier > cursor]
            for d, o in await asyncio.gather(*(one(d) for d in group)):
                if o.status in ("unchanged", "skipped"):
                    counts.skipped += 1
                else:
                    counts.processed += 1
                counts.chunks += o.chunks
                counts.tokens += o.tokens
                if o.status == "failed":
                    counts.errors.append({"document": d.identifier, "error": o.error})
                if dry_run and o.status not in ("unchanged",):
                    counts.plan.append({"document": d.identifier, "title": d.title, "action": o.status, "chunks": o.chunks})
            if group and save_cursor and not dry_run:
                await save_cursor(group[-1].identifier, counts)
        # Records that are gone: file sources are always read whole; Hub sources compare with the live id list.
        known = await self.store.identities(source["id"])
        live = await current_ids(self.pool, source["source_type"])
        if source["source_type"] in FILE_SOURCES:
            gone = [k for k, v in known.items() if v["deleted_at"] is None and k not in seen]
        elif live is not None:
            gone = [k for k, v in known.items() if v["deleted_at"] is None and k not in live]
        else:
            gone = []
        if gone:
            if dry_run:
                counts.plan += [{"document": g, "action": "retire"} for g in gone]
            else:
                counts.retired = await self.store.retire(source["id"], gone)
        if not dry_run:
            ok = not counts.errors
            await self.store.set_source(source["id"], status="ok" if ok else "failed",
                                        last_error=None if ok else f"{len(counts.errors)} document(s) failed; see the job",
                                        **({"last_successful_sync_at": started} if ok else {}))
        return counts

    async def ingest_upload(self, org: str, *, title: str, filename: str, data: bytes, mime: str, visibility: str,
                            created_by: str, permissions: list[tuple[str, str]] | None = None) -> Outcome:
        kb = await self.store.ensure_kb(org, "uploads", "Uploaded documents", "uploads")
        source_id = await self.store.ensure_source(org, kb, "upload", "Documents uploaded by admins", "admin-upload", sync_frequency="manual")
        pages = None
        if mime == "application/pdf" or filename.lower().endswith(".pdf"):
            pages = await asyncio.to_thread(pdf_pages, data)
            text, doc_type = "\n\n".join(pages), "pdf"
        else:
            text, doc_type = data.decode("utf-8", errors="replace"), "markdown" if filename.lower().endswith((".md", ".markdown")) else "text"
        text, removed = redact(text)
        ident = "upload:" + re.sub(r"[^a-z0-9._-]+", "-", filename.lower()).strip("-")[:150]
        doc = SourceDoc(identifier=ident, title=title, document_type=doc_type, text=text, pages=pages, visibility=visibility,
                        permissions=permissions or [],
                        metadata={"filename": filename, "uploaded_by": created_by, "date": datetime.now(UTC).date().isoformat(),
                                  "redacted_lines": removed, "origin": "admin upload"})
        return await self.ingest(org, source_id, doc)

    async def rebuild_embeddings(self, org: str) -> Counts:
        """Fills in chunks with no embedding, or one from another model (after RAG_EMBEDDING_MODEL changed)."""
        counts = Counts()
        if not self.provider:
            counts.errors.append({"error": "VOYAGE_API_KEY is not set."})
            return counts
        while True:
            rows = await self.store.missing_embeddings(org, self.provider.model, limit=200)
            if not rows:
                return counts
            reuse = await self.store.reusable_embeddings([r["content_hash"] for r in rows], self.provider.model, self.provider.dimensions)
            todo = [r for r in rows if r["content_hash"] not in reuse]
            if todo:
                out = await self.provider.embed_documents([r["contextual_content"] for r in todo])
                counts.tokens += out.tokens
                reuse.update({r["content_hash"]: v for r, v in zip(todo, out.vectors, strict=True)})
            await self.store.set_embeddings([(r["id"], reuse[r["content_hash"]]) for r in rows], self.provider.model, self.provider.dimensions)
            counts.processed += len(rows)


async def ensure_builtin(store: RagStore) -> dict[str, str]:
    """The built-in knowledge bases and sources (idempotent). Returns {source_type: source id}."""
    org = rag_settings().organization_id
    out = {}
    for slug, name, category, kb_cfg, stype, sname, ref, _ in BUILTIN:
        kb = await store.ensure_kb(org, slug, name, category, configuration=kb_cfg)
        out[stype] = await store.ensure_source(org, kb, stype, sname, ref, sync_frequency="manual" if stype == "upload" else "scheduled")
    return out


# ---------------------------------------------------------------- jobs


async def run_job(indexer: Indexer, job: dict) -> None:
    store, org = indexer.store, job["organization_id"]
    started = time.monotonic()
    try:
        if job["job_type"] in ("sync_source", "reindex_source"):
            source = await store.source(org, job["source_id"])
            if not source:
                raise ValueError("The source no longer exists.")
            full = job["job_type"] == "reindex_source" or bool((job.get("payload") or {}).get("full"))

            async def save(cursor: str, c: Counts) -> None:
                await store.finish_job(job["id"], "running", cursor={"after": cursor}, processed_documents=c.processed,
                                       skipped_documents=c.skipped, generated_chunks=c.chunks, embedding_tokens=c.tokens)

            if job["job_type"] == "reindex_source":
                # Re-chunk and re-embed everything (reusing identical embeddings): forget the stored hashes.
                await store._all(f"update {store.n.t('documents')} set content_hash = '' where source_id = %s", source["id"])
            resume = (job.get("cursor") or {}).get("after")
            c = await indexer.sync_source(org, source, dry_run=job["dry_run"], full=full, cursor=resume, save_cursor=save)
        elif job["job_type"] == "reindex_document":
            doc = await store.document(org, job["document_id"])
            if not doc:
                raise ValueError("The document no longer exists.")
            source = await store.source(org, doc["source_id"])
            if source["source_type"] == "upload":
                c = Counts()
                await store._all(f"update {store.n.t('documents')} set content_hash = '' where id = %s", doc["id"])
                o = await indexer.ingest(org, source["id"], SourceDoc(doc["source_identifier"], doc["title"], doc["document_type"], doc["content"],
                                                                      metadata=doc["metadata"], visibility=doc["visibility"],
                                                                      permissions=[(p["principal_type"], p["principal_id"]) for p in await store.permissions(doc["id"])]),
                                         force=True)
                c.processed, c.chunks, c.tokens = 1, o.chunks, o.tokens
                if o.error:
                    c.errors.append({"document": doc["source_identifier"], "error": o.error})
            else:
                await store._all(f"update {store.n.t('documents')} set content_hash = '' where id = %s", doc["id"])
                c = await indexer.sync_source(org, source, full=True)
        elif job["job_type"] == "rebuild_embeddings":
            c = await indexer.rebuild_embeddings(org)
        elif job["job_type"] == "reconcile":
            c = Counts()
            for source in await store.sources(org):
                live = await current_ids(indexer.pool, source["source_type"])
                if live is None:
                    continue
                known = await store.identities(source["id"])
                c.retired += await store.retire(source["id"], [k for k, v in known.items() if v["deleted_at"] is None and k not in live])
        else:
            raise ValueError(f"Unknown job type {job['job_type']}.")
        status = "failed" if c.errors and not c.processed else "done"
        payload = {**(job.get("payload") or {}), "seconds": round(time.monotonic() - started, 1), "retired": c.retired,
                   **({"plan": c.plan[:500]} if job["dry_run"] else {})}
        await store.finish_job(job["id"], status, processed_documents=c.processed, skipped_documents=c.skipped,
                               generated_chunks=c.chunks, embedding_tokens=c.tokens, errors=c.errors, payload=payload)
    except Exception as error:  # a job never takes Kohda down; it's marked failed with the reason
        log.exception("RAG job %s failed", job["id"])
        await store.finish_job(job["id"], "failed", errors=[{"error": str(error)[:500]}])
        if job["job_type"] in ("sync_source", "reindex_source") and job.get("source_id"):
            await store.set_source(job["source_id"], status="failed", last_error=str(error)[:500])


class Worker:
    """Runs queued jobs, and (RAG_AUTO_INDEX_ENABLED) queues a sync of every scheduled source on an interval."""

    def __init__(self, indexer: Indexer):
        self.indexer = indexer
        self.task: asyncio.Task | None = None
        self.wake = asyncio.Event()

    def start(self) -> None:
        self.task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        s = rag_settings()
        org = s.organization_id
        next_sync = time.monotonic() + 60  # give the service a minute to settle after a deploy
        try:
            await self.indexer.store.requeue_stale()
        except Exception:
            log.exception("RAG: couldn't requeue stale jobs")
        while True:
            try:
                if s.auto_index_enabled and time.monotonic() >= next_sync:
                    next_sync = time.monotonic() + s.sync_interval_minutes * 60
                    for src in await self.indexer.store.sources(org):
                        if src["is_active"] and src["sync_frequency"] == "scheduled":
                            await self.indexer.store.add_job(org, "sync_source", source_id=src["id"], created_by="schedule")
                job = await self.indexer.store.claim_job(org)
                if job:
                    await run_job(self.indexer, job)
                    continue
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("RAG worker loop error")
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), 5)
            except TimeoutError:
                pass
