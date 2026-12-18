"""Kohda RAG tests. Unit tests need nothing. Database tests need RAG_TEST_DATABASE_URL: an isolated Postgres with
pgvector (never the real database), e.g. docker run -p 127.0.0.1:5434:5432 -e POSTGRES_PASSWORD=kohda pgvector/pgvector:pg17. No network
calls: Voyage is mocked at the HTTP layer and a deterministic embedder stands in for it elsewhere.

env: a migrated, empty test database with RAG on."""

from __future__ import annotations

import pytest
from rag_support import HUB_TABLES, TEST_DB, HashEmbedder

from kohda.rag import runtime
from kohda.rag.config import rag_settings


@pytest.fixture
async def env(monkeypatch):
    """A migrated, empty ai schema and empty Hub tables in the isolated test database; RAG on with a stand-in embedder."""
    if not TEST_DB:
        pytest.skip("set RAG_TEST_DATABASE_URL")
    for k, v in {"RAG_ENABLED": "true", "RAG_VOYAGE_API_KEY": "", "VOYAGE_API_KEY": "", "RAG_MIN_SIMILARITY": "0.2",
                 "RAG_MEMORY_ENABLED": "true", "RAG_TECHNICAL_INDEX_ENABLED": "true", "RAG_AUTO_INDEX_ENABLED": "false",
                 "RAG_ORGANIZATION_ID": "spacematch", "RAG_MAX_CONTEXT_TOKENS": "6000", "RAG_SUMMARIES_ENABLED": "false",
                 "RAG_PROMPT_MODE": "full"}.items():
        monkeypatch.setenv(k, v)
    rag_settings.cache_clear()
    from kohda.rag import db
    from kohda.rag.cli import pool_for

    pool = await pool_for(TEST_DB)
    async with pool.connection() as conn:
        await conn.execute("create extension if not exists vector")
        await conn.execute(HUB_TABLES)
        await conn.execute("truncate public.listing_events, public.cma_reports, public.listing_plans, public.listings, public.users, public.email_templates cascade")
        await db.migrate(conn)
        await conn.execute("truncate ai.document_chunks, ai.document_permissions, ai.documents, ai.sources, ai.knowledge_bases, ai.memories, "
                           "ai.retrieval_logs, ai.sync_jobs, ai.conversation_summaries, ai.feedback cascade")
        await conn.execute("""insert into public.users (id, email, role) values ('ua','ann@spacematch.test','agent'), ('ub','bob@spacematch.test','agent'),
            ('uk','ken@spacematch.test','broker'), ('uo','olive@spacematch.test','ops'), ('ud','dee@spacematch.test','admin')""")
        await conn.execute("""insert into public.listings (id, address, mls_number, agent_email) values
            ('L1', '12 Oak St, Chicago', '11223344', 'ann@spacematch.test'), ('L2', '9 Elm Ave, Chicago', '55667788', 'bob@spacematch.test')""")
    embedder = HashEmbedder()
    r = await runtime.start(pool, provider=embedder, run_worker=False)
    assert r is not None, runtime.status()
    yield {"pool": pool, "rag": r, "embedder": embedder}
    await runtime.stop()
    await pool.close()
    rag_settings.cache_clear()
