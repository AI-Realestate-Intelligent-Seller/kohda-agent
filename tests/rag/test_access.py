"""Who may read what: live Hub access, documents, organizations, technical knowledge, shared channels, roles."""

from __future__ import annotations

from rag_support import (
    ADMIN,
    AGENT_A,
    AGENT_B,
    BROKER,
    HELP,
    OPS,
    cma_doc,
    needs_db,
    set_kb,
    src,
)

from kohda.core.caller import Caller
from kohda.rag.access import Scope, scope_of
from kohda.rag.ingestion.sources import SourceDoc


@needs_db()
async def test_listing_knowledge_follows_hub_access_live(env):
    r, pool = env["rag"], env["pool"]
    await cma_doc(r, "L1", "Kitchen remodel adds value; recommended price $425,000.")
    q = "recommended price kitchen remodel"
    assert (await r.retriever.search(scope_of(AGENT_A), q, log=False)).hits          # Ann's listing
    assert not (await r.retriever.search(scope_of(AGENT_B), q, log=False)).hits      # Bob's isn't
    assert (await r.retriever.search(scope_of(OPS), q, log=False)).hits              # staff see all
    assert not (await r.retriever.search(scope_of(BROKER), q, log=False)).hits      # not Ann's broker
    async with pool.connection() as conn:
        await conn.execute("update public.users set broker_id = 'uk', broker_status = 'pending' where id = 'ua'")
    assert not (await r.retriever.search(scope_of(BROKER), q, log=False)).hits      # pending link: no
    async with pool.connection() as conn:
        await conn.execute("update public.users set broker_status = 'active' where id = 'ua'")
    assert (await r.retriever.search(scope_of(BROKER), q, log=False)).hits          # active broker: view
    # Reassigned to Bob: Ann loses it at once, no re-index needed.
    async with pool.connection() as conn:
        await conn.execute("update public.listings set agent_email = 'bob@spacematch.test' where id = 'L1'")
    assert not (await r.retriever.search(scope_of(AGENT_A), q, log=False)).hits
    assert (await r.retriever.search(scope_of(AGENT_B), q, log=False)).hits
    # Deleted listing: nobody, staff included.
    async with pool.connection() as conn:
        await conn.execute("delete from public.listings where id = 'L1'")
    assert not (await r.retriever.search(scope_of(OPS), q, log=False)).hits


@needs_db()
async def test_get_document_and_neighbours_are_access_checked(env):
    r = env["rag"]
    out = await cma_doc(r, "L1")
    assert await r.retriever.document(scope_of(AGENT_A), out.document_id, 0)
    assert await r.retriever.document(scope_of(AGENT_B), out.document_id, 0) == []
    text, _, bad = await r.run_tool(AGENT_B, "get_document", {"document_id": out.document_id}, thread_id="t", offset=0, app="the Hub", already=[])
    assert bad and "isn't available" in text


@needs_db()
async def test_organization_isolation(env, monkeypatch):
    r = env["rag"]
    await r.indexer.ingest("spacematch", await src(r, "docs"), HELP)
    other = Scope("other-brokerage", AGENT_A.id, AGENT_A.email, "admin", True, True)
    assert not (await r.retriever.search(other, "request a CMA comparable", log=False)).hits


@needs_db()
async def test_technical_knowledge_is_admin_only_and_never_in_channels(env):
    r = env["rag"]
    code = SourceDoc("backend/src/modules/cma/cma.service.ts", "backend/src/modules/cma/cma.service.ts", "code",
                     "export async function requestCma(actor, body) {\n  // queues the CMA builder job\n  return queue(body);\n}",
                     visibility="technical", metadata={"path": "backend/src/modules/cma/cma.service.ts", "module": "cma"})
    await r.indexer.ingest("spacematch", await src(r, "code"), code)
    q = "requestCma queues the CMA builder job"
    assert (await r.retriever.search(scope_of(ADMIN), q, log=False)).hits
    assert not (await r.retriever.search(scope_of(OPS), q, log=False)).hits
    assert not (await r.retriever.search(scope_of(AGENT_A), q, log=False)).hits
    assert not (await r.retriever.search(scope_of(Caller(**{**ADMIN.__dict__, "channel": "slack_channel"}), "slack_channel"), q, log=False)).hits
    text, _, bad = await r.run_tool(AGENT_A, "search_knowledge", {"query": q, "category": "technical"}, thread_id="t", offset=0, app="the Hub", already=[])
    assert bad and "isn't available" in text


@needs_db()
async def test_shared_slack_channel_gets_no_private_knowledge(env):
    r = env["rag"]
    await cma_doc(r, "L1", "Seller is motivated; private pricing note $425,000.")
    await r.indexer.ingest("spacematch", await src(r, "docs"), HELP)
    ann_in_channel = Caller(**{**AGENT_A.__dict__, "channel": "slack_channel"})
    res = await r.retriever.search(scope_of(ann_in_channel, "slack_channel"), "private pricing note seller motivated request CMA", log=False)
    assert all(h.row["entity_id"] is None for h in res.hits)


@needs_db()
async def test_knowledge_base_switch_and_roles(env):
    r = env["rag"]
    await r.indexer.ingest("spacematch", await src(r, "docs"), HELP)
    await set_kb(r, "hub-docs", configuration={"roles": ["admin"]})
    assert not (await r.retriever.search(scope_of(AGENT_A), "request a CMA comparable", log=False)).hits
    assert (await r.retriever.search(scope_of(ADMIN), "request a CMA comparable", log=False)).hits
    await set_kb(r, "hub-docs", is_active=False, configuration={})
    assert not (await r.retriever.search(scope_of(ADMIN), "request a CMA comparable", log=False)).hits
