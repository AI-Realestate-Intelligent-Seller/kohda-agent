"""Ingestion: idempotent, versioned, safe on failure and concurrency; Hub source syncs and dry runs."""

from __future__ import annotations

import asyncio

from rag_support import AGENT_A, HELP, HashEmbedder, cma_doc, live_chunks, needs_db, src

from kohda.rag.access import scope_of
from kohda.rag.embeddings import EmbeddingError
from kohda.rag.ingestion.sources import SourceDoc
from kohda.rag.store import Filters


@needs_db()
async def test_ingest_is_idempotent_and_reuses_embeddings(env):
    r, emb = env["rag"], env["embedder"]
    sid = await src(r, "docs")
    first = await r.indexer.ingest("spacematch", sid, HELP)
    assert first.status == "created" and first.chunks >= 2
    calls = len(emb.calls)
    second = await r.indexer.ingest("spacematch", sid, HELP)
    assert second.status == "unchanged" and len(emb.calls) == calls  # nothing re-embedded
    docs = await r.store.documents("spacematch", source_id=sid)
    assert len(docs) == 1 and docs[0]["version"] == 1
    # The same text under another identity: chunks reused from the first (no new embedding request).
    copy = SourceDoc("help:cma-copy", HELP.title, HELP.document_type, HELP.text)
    out = await r.indexer.ingest("spacematch", sid, copy)
    assert out.reused == out.chunks and len(emb.calls) == calls


@needs_db()
async def test_new_version_replaces_old_atomically(env):
    r = env["rag"]
    await cma_doc(r, text="Recommended list price is $425,000.")
    out = await cma_doc(r, text="Recommended list price is $410,000 after the price review.")
    assert out.status == "updated"
    chunks = await live_chunks(r, out.document_id)
    assert {c["document_version"] for c in chunks} == {2}
    res = await r.retriever.search(scope_of(AGENT_A), "recommended list price", log=False)
    text = " ".join(h.row["content"] for h in res.hits)
    assert "$410,000" in text and "$425,000" not in text


@needs_db()
async def test_failed_embedding_keeps_previous_version(env):
    r = env["rag"]
    ok = await cma_doc(r, text="Original analysis: price $425,000.")

    class Broken(HashEmbedder):
        async def embed_documents(self, texts):
            raise EmbeddingError("Voyage answered 503", retryable=True)

    r.indexer.provider = Broken()
    bad = await cma_doc(r, text="New analysis that never finished embedding.")
    assert bad.status == "failed"
    doc = await r.store.document("spacematch", ok.document_id)
    assert doc["status"] == "indexed" and doc["active_version"] == 1 and "Original" in doc["content"]


@needs_db()
async def test_concurrent_indexing_of_one_document(env):
    r = env["rag"]
    sid = await src(r, "docs")
    variants = [SourceDoc("help:race", "Race", "markdown", f"# Race\n\nVersion {i} of the text about showings.") for i in range(4)]
    await asyncio.gather(*(r.indexer.ingest("spacematch", sid, d) for d in variants))
    docs = await r.store.documents("spacematch", source_id=sid)
    assert len(docs) == 1
    chunks = await live_chunks(r, docs[0]["id"])
    assert len({c["document_version"] for c in chunks}) == 1 and chunks  # one consistent version is live


@needs_db()
async def test_hub_sources_sync_and_deletions(env):
    r, pool = env["rag"], env["pool"]
    async with pool.connection() as conn:
        await conn.execute("""insert into public.cma_reports (id, listing_id, version, status, published_at, analysis, content) values
            ('R1', 'L1', 1, 'published', now(), '{"estimatedValue": 420000, "valueRange": {"low": 400000, "high": 440000}, "method": ["Adjusted sold comparables"]}',
             '{"pricingRecommendation": "List at $425,000.", "recommendedListPrice": 425000}')""")
        await conn.execute("""insert into public.listing_events (id, listing_id, kind, status, title, body, interest) values
            ('E1', 'L1', 'feedback', 'published', 'Showing Saturday', 'Buyers loved the kitchen but thought the price was high.', 'Medium')""")
        await conn.execute("""insert into public.email_templates (id, title, segment, subject, body, status) values
            ('T1', 'Price reduction', 'sellers', 'An update on your home', 'Hi, here is our plan.', 'team'),
            ('T2', 'Private draft', 'sellers', 'Draft', 'Not approved.', 'mine')""")
    from kohda.rag.ingestion.indexing import ensure_builtin

    ids = await ensure_builtin(r.store)
    for stype in ("hub_cma", "hub_listing_events", "hub_email_templates"):
        c = await r.indexer.sync_source("spacematch", await r.store.source("spacematch", ids[stype]))
        assert not c.errors, c.errors
    found = await r.retriever.search(scope_of(AGENT_A), "what did buyers say about the kitchen", log=False)
    assert any("kitchen" in h.row["content"] for h in found.hits)
    templates = await r.store.documents("spacematch", source_id=ids["hub_email_templates"])
    assert [d["title"] for d in templates] == ["Email template: Price reduction"]  # only approved ones
    # The report is deleted in the Hub: gone from search after the next sync (and at once via the live listing check).
    async with pool.connection() as conn:
        await conn.execute("delete from public.cma_reports where id = 'R1'")
    c = await r.indexer.sync_source("spacematch", await r.store.source("spacematch", ids["hub_cma"]))
    assert c.retired == 1
    res = await r.retriever.search(scope_of(AGENT_A), "List at $425,000 pricing recommendation", filters=Filters(category="cma"), log=False)
    assert not res.hits


@needs_db()
async def test_dry_run_changes_nothing(env):
    r = env["rag"]
    from kohda.rag.ingestion.indexing import ensure_builtin

    ids = await ensure_builtin(r.store)
    c = await r.indexer.sync_source("spacematch", await r.store.source("spacematch", ids["skills"]), dry_run=True)
    assert c.plan and all(p["action"] == "would_index" for p in c.plan)
    assert await r.store.documents("spacematch", source_id=ids["skills"]) == []
    assert env["embedder"].calls == []
