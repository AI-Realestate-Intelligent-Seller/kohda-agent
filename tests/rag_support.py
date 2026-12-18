"""Shared setup for the RAG tests: an isolated Postgres with pgvector (RAG_TEST_DATABASE_URL), minimal copies of the Hub
tables RAG reads, and a deterministic embedder. Never points at the real database.

Also the RAG test people and helpers shared by tests/rag/ and tests/api/."""

from __future__ import annotations

import hashlib
import math
import os

import httpx
import pytest

from kohda.core.caller import Caller
from kohda.rag.config import RagSettings
from kohda.rag.embeddings import Embedded, VoyageEmbedder, estimate_tokens
from kohda.rag.ingestion.sources import SourceDoc

AGENT_A = Caller(id="ua", name="Ann Agent", email="ann@spacematch.test", role="agent")
AGENT_B = Caller(id="ub", name="Bob Agent", email="bob@spacematch.test", role="agent")
OPS = Caller(id="uo", name="Olive Ops", email="olive@spacematch.test", role="ops")
ADMIN = Caller(id="ud", name="Dee Admin", email="dee@spacematch.test", role="admin")
BROKER = Caller(id="uk", name="Ken Broker", email="ken@spacematch.test", role="broker")


def voyage(handler) -> VoyageEmbedder:
    s = RagSettings(_env_file=None, voyage_api_key="test-key", embedding_batch_size=2, embedding_max_retries=2)
    return VoyageEmbedder(s, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def src(r, stype: str) -> str:
    rows = await r.store.sources("spacematch")
    return next(s["id"] for s in rows if s["source_type"] == stype)


HELP = SourceDoc("help:cma", "How to request a CMA", "markdown",
                 "# Requesting a CMA\n\nOpen Price a home at /new, pick the listing and press Request CMA. The CMA Builder collects "
                 "comparable properties, then the agent reviews and publishes it.\n\n# Comparables\n\nComparable properties are sold "
                 "homes nearby with similar beds, baths and square feet, scored by distance and recency.")


async def cma_doc(r, listing="L1", text="Recommended list price is $425,000 based on four sold comparables.", version=1):
    doc = SourceDoc(f"cma-{listing}-{version}", f"CMA v{version}: {listing}", "cma_report", f"# CMA\n\n{text}",
                    metadata={"property": listing, "report_version": version}, entity_type="listing", entity_id=listing,
                    visibility="restricted", permissions=[("listing", listing)], source_url=f"/listings/{listing}/cma")
    return await r.indexer.ingest("spacematch", await src(r, "hub_cma"), doc)


async def live_chunks(r, doc_id: str) -> list[dict]:
    """The chunks of a document's live version."""
    return await r.store._all(
        f"""select c.document_version from {r.names.t('document_chunks')} c join {r.names.t('documents')} d
              on d.id = c.document_id and c.document_version = d.active_version where c.document_id = %s""", doc_id)


async def set_kb(r, slug: str, **fields) -> None:
    """Limit or switch off a knowledge base (no route does this: SQL or a future admin screen)."""
    from psycopg.types.json import Jsonb
    sets = ", ".join(f"{k} = %s" for k in fields)
    vals = [Jsonb(v) if k == "configuration" else v for k, v in fields.items()]
    await r.store._all(f"update {r.names.t('knowledge_bases')} set {sets} where organization_id = %s and slug = %s", *vals, "spacematch", slug)


def rag_app():
    """Just Kohda's RAG routes, with a stand-in for api/security.py's header auth: X-Who names one of the test people."""
    from fastapi import FastAPI, Header, Request
    from fastapi.responses import JSONResponse

    from kohda.api import security
    from kohda.api.routes import knowledge, memories
    from kohda.core.errors import KohdaError

    people = {"ann": AGENT_A, "bob": AGENT_B, "olive": OPS, "dee": ADMIN}

    def caller(x_who: str = Header()) -> Caller:
        return people[x_who]

    def admin(x_who: str = Header()) -> Caller:
        if people[x_who].role != "admin":
            raise KohdaError(403, "forbidden", "Admins only.")
        return people[x_who]

    def staff(x_who: str = Header()) -> Caller:
        if people[x_who].role not in ("admin", "ops"):
            raise KohdaError(403, "forbidden", "Staff only.")
        return people[x_who]

    app = FastAPI()

    @app.exception_handler(KohdaError)
    async def kohda_error(_request: Request, error: KohdaError):
        return JSONResponse({"error": {"code": error.code, "message": error.message}}, status_code=error.status)

    app.include_router(memories.router)
    app.include_router(knowledge.router)
    app.dependency_overrides.update({security.caller: caller, security.admin: admin, security.staff: staff})
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kohda")


TEST_DB = os.environ.get("RAG_TEST_DATABASE_URL", "")

HUB_TABLES = """
create table if not exists public.users (id text primary key, email text not null, role text not null, broker_id text, broker_status text);
create table if not exists public.listings (id text primary key, address text not null, mls_number text, agent_email text not null,
  agent_name text not null default 'Agent', price_cents bigint, status text not null default 'Active', updated_at timestamptz not null default now());
create table if not exists public.cma_reports (id text primary key, listing_id text not null references public.listings(id) on delete cascade,
  version int not null, status text not null, published_at timestamptz, updated_at timestamptz not null default now(), analysis jsonb,
  content jsonb not null default '{}', override jsonb, asking_price_cents bigint);
create table if not exists public.listing_events (id text primary key, listing_id text not null references public.listings(id) on delete cascade,
  kind text not null, status text not null, title text not null, body text, interest text, price_opinion text, rating text, "when" text,
  agent_only text, source text not null default 'agent', created_at timestamptz not null default now(), updated_at timestamptz not null default now());
create table if not exists public.listing_plans (id text primary key, listing_id text not null references public.listings(id) on delete cascade,
  status text not null, plan jsonb, notes text, neighborhood text, finished_at timestamptz, updated_at timestamptz not null default now());
create table if not exists public.email_templates (id text primary key, title text not null, segment text not null, subject text not null,
  body text not null, status text not null, updated_at timestamptz not null default now());
"""


def needs_db():
    return pytest.mark.skipif(not TEST_DB, reason="set RAG_TEST_DATABASE_URL to an isolated Postgres with pgvector")


class HashEmbedder:
    """Deterministic stand-in for tests: words hashed into a fixed-size vector, so texts sharing words are close.
    Lives with the tests: no setting selects it."""

    def __init__(self, dimensions: int = 1024, model: str = "test-hash"):
        self.model, self.dimensions = model, dimensions
        self.calls: list[tuple[str, int]] = []

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dimensions
        for word in text.lower().split():
            w = "".join(ch for ch in word if ch.isalnum())
            if len(w) > 2:
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dimensions] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    async def embed_documents(self, texts: list[str]) -> Embedded:
        self.calls.append(("document", len(texts)))
        return Embedded([self._vec(t) for t in texts], sum(estimate_tokens(t) for t in texts), self.model, self.dimensions)

    async def embed_query(self, text: str) -> Embedded:
        self.calls.append(("query", 1))
        return Embedded([self._vec(text)], estimate_tokens(text), self.model, self.dimensions)
