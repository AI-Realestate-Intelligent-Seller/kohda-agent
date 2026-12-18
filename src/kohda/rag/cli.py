"""`uv run kohda-rag …`: run from kohda/. Uses KOHDA_DATABASE_URL (or --database-url) and the RAG_* settings.

  migrate [--dry-run]                      create the ai schema (additive; prints what it would apply with --dry-run)
  rollback 0001 --yes                      drop what migration 0001 added (see 0001_ai_schema.down.sql)
  status                                   configuration problems, sources, counts, jobs
  sources                                  the knowledge sources and their ids
  sync <source type | all> [--dry-run] [--full] [--queue]
                                           index (backfill) a source now, or queue it for the running service
  reindex-document <document id>           re-chunk and re-embed one document
  retry-failed                             queue again every failed job
  rebuild-embeddings                       embed chunks that have none, or were made by another model
  reconcile                                remove knowledge whose Hub record is gone
  search "<query>" [--email E --role R --user-id U] [--channel web|slack_channel]
                                           what that person would get (never more)
  import-memories                          copy kohda.memories notes into ai.memories (memory feature)
  eval [--dataset path] [--json] [--keep] [--pace S]
                                           run the retrieval evaluation set (rag/evaluation/queries.yaml)

Nothing is sent to Voyage except by sync/reindex/rebuild/search/eval, and only for the sources you name.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from typing import Any

from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.rag import db
from kohda.rag.access import detect_hub_tables, scope_of
from kohda.rag.config import rag_settings
from kohda.rag.embeddings import embedder
from kohda.rag.ingestion.indexing import Indexer, ensure_builtin, run_job
from kohda.rag.memory.memories import Memories
from kohda.rag.retrieval import Retriever
from kohda.rag.store import RagStore


async def pool_for(url: str):
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(url, open=False, max_size=6, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row,
                                                                     "options": "-c search_path=kohda,public"})
    await pool.open()
    return pool


async def ready_store(pool: Any) -> RagStore:
    async with pool.connection() as conn:
        names, why = await db.ready(conn)
        if not names:
            sys.exit(f"RAG isn't ready: {why}")
        await detect_hub_tables(conn)
    return RagStore(pool, names)


def out(value: Any, as_json: bool = True) -> None:
    print(json.dumps(value, indent=2, default=str) if as_json else value)


async def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="kohda-rag", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--database-url", default=None, help="defaults to KOHDA_DATABASE_URL")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate")
    m.add_argument("--dry-run", action="store_true")
    rb = sub.add_parser("rollback")
    rb.add_argument("name", choices=list(db.MIGRATIONS) + ["0001"])
    rb.add_argument("--yes", action="store_true")
    sub.add_parser("status")
    sub.add_parser("sources")
    sy = sub.add_parser("sync")
    sy.add_argument("source")
    sy.add_argument("--dry-run", action="store_true")
    sy.add_argument("--full", action="store_true")
    sy.add_argument("--queue", action="store_true", help="queue for the running Kohda instead of running here")
    rd = sub.add_parser("reindex-document")
    rd.add_argument("document_id")
    sub.add_parser("retry-failed")
    sub.add_parser("rebuild-embeddings")
    sub.add_parser("reconcile")
    se = sub.add_parser("search")
    se.add_argument("query")
    se.add_argument("--email", default="cli@localhost")
    se.add_argument("--role", default="admin")
    se.add_argument("--user-id", default="cli")
    se.add_argument("--channel", default="web", choices=["web", "slack_dm", "slack_channel", "coding"])
    sub.add_parser("import-memories")
    ev = sub.add_parser("eval")
    ev.add_argument("--dataset", default=None)
    ev.add_argument("--json", action="store_true")
    ev.add_argument("--keep", action="store_true", help="keep the eval index (kohda-eval organization) for the next run")
    ev.add_argument("--pace", type=float, default=0.0, help="seconds between queries (21 for Voyage's 3-requests-a-minute tier)")
    a = p.parse_args(argv)

    url = a.database_url or settings().database_url
    if not url:
        sys.exit("Set KOHDA_DATABASE_URL (or pass --database-url).")
    logging.basicConfig(level=logging.INFO if rag_settings().debug else logging.WARNING)
    pool = await pool_for(url)
    try:
        if a.cmd == "migrate":
            async with pool.connection() as conn:
                done = await db.migrate(conn, dry_run=a.dry_run)
            print(("Would apply: " if a.dry_run else "Applied: ") + (", ".join(done) or "nothing (up to date)"))
            return
        if a.cmd == "rollback":
            if not a.yes:
                sys.exit("This deletes the ai schema and everything indexed in it. Run again with --yes.")
            name = "0001_ai_schema" if a.name == "0001" else a.name
            async with pool.connection() as conn:
                await db.rollback(conn, name)
            print(f"Rolled back {name}.")
            return
        store = await ready_store(pool)
        org = rag_settings().organization_id
        sources = await ensure_builtin(store)
        indexer = Indexer(store, pool)
        if a.cmd == "status":
            out({"problems": rag_settings().problems(), "embedding": {"model": rag_settings().embedding_model, "configured": embedder() is not None},
                 "stats": await store.stats(org), "sources": [{k: s[k] for k in ("id", "source_type", "name", "status", "documents", "failed", "last_successful_sync_at", "last_error")}
                                                              for s in await store.sources(org)]})
        elif a.cmd == "sources":
            for s in await store.sources(org):
                print(f"{s['id']}  {s['source_type']:<20} {s['status']:<8} {s['documents']:>5} docs  {s['name']}")
        elif a.cmd == "sync":
            chosen = list(sources.items()) if a.source == "all" else [(a.source, sources.get(a.source) or a.source)]
            for stype, sid in chosen:
                src = await store.source(org, sid)
                if not src:
                    sys.exit(f"Unknown source {a.source} (use a type from `kohda-rag sources` or an id).")
                if src["source_type"] == "upload":
                    continue
                if src["source_type"] == "code" and not rag_settings().technical_index_enabled:
                    print("code: skipped (RAG_TECHNICAL_INDEX_ENABLED is false)")
                    continue
                if a.queue:
                    print(stype, "queued", await store.add_job(org, "reindex_source" if a.full else "sync_source", source_id=src["id"], dry_run=a.dry_run, created_by="cli"))
                    continue
                job_id = await store.add_job(org, "reindex_source" if a.full else "sync_source", source_id=src["id"], dry_run=a.dry_run, created_by="cli")
                job = await store._one(f"update {store.n.t('sync_jobs')} set status = 'running', started_at = now(), attempt_count = attempt_count + 1 where id = %s returning *", job_id)
                await run_job(indexer, job)
                done = await store._one(f"select * from {store.n.t('sync_jobs')} where id = %s", job_id)
                print(f"{src['source_type']}: {done['status']}; changed {done['processed_documents']}, unchanged {done['skipped_documents']}, "
                      f"chunks {done['generated_chunks']}, embedding tokens {done['embedding_tokens']}, retired {(done['payload'] or {}).get('retired', 0)}")
                for e in done["errors"][:10]:
                    print("  error:", e)
                if a.dry_run:
                    for step in (done["payload"] or {}).get("plan", [])[:200]:
                        print("  would", step.get("action"), step.get("document"), f"({step.get('chunks', 0)} chunks)")
        elif a.cmd == "reindex-document":
            job_id = await store.add_job(org, "reindex_document", document_id=a.document_id, created_by="cli")
            job = await store._one(f"update {store.n.t('sync_jobs')} set status = 'running', started_at = now() where id = %s returning *", job_id)
            await run_job(indexer, job)
            out(await store._one(f"select status, processed_documents, generated_chunks, embedding_tokens, errors from {store.n.t('sync_jobs')} where id = %s", job_id))
        elif a.cmd == "retry-failed":
            rows = await store._all(f"select id from {store.n.t('sync_jobs')} where organization_id = %s and status = 'failed'", org)
            for r in rows:
                await store.retry_job(org, r["id"])
            print(f"Queued again: {len(rows)} job(s). The running Kohda picks them up (or run `sync`).")
        elif a.cmd in ("rebuild-embeddings", "reconcile"):
            job_id = await store.add_job(org, a.cmd.replace("-", "_"), created_by="cli")
            job = await store._one(f"update {store.n.t('sync_jobs')} set status = 'running', started_at = now() where id = %s returning *", job_id)
            await run_job(indexer, job)
            out(await store._one(f"select status, processed_documents, embedding_tokens, payload, errors from {store.n.t('sync_jobs')} where id = %s", job_id))
        elif a.cmd == "search":
            from kohda.agent_folder.skills import load_all

            agent, _ = load_all()
            caller = Caller(id=a.user_id, name=a.email, email=a.email, role=a.role, channel=a.channel)
            res = await Retriever(store, embedder()).search(scope_of(caller, a.channel), a.query, strategy="cli", explain=True, log=False, app=agent.app)
            out({"durationMs": res.duration_ms, "contextTokens": res.context_tokens, "error": res.error,
                 "final": [h.view() for h in res.hits]})
        elif a.cmd == "import-memories":
            print(f"Imported {await Memories(store, embedder()).import_legacy(org)} note(s).")
        elif a.cmd == "eval":
            from kohda.rag.evaluation.evaluate import run as run_eval

            report = await run_eval(store, a.dataset, keep=a.keep, pace=a.pace)
            out(report) if a.json else print(report["summary_text"])
    finally:
        prov = embedder()
        if prov:
            await prov.close()
        await pool.close()


def run() -> None:
    asyncio.run(main())
