"""The retrieval evaluation (`uv run kohda-rag eval`): eval/queries.yaml against the real retrieval code.

Everything happens in a separate organization (kohda-eval): its own knowledge base, the real skill guides plus the
invented fixtures, indexed with the configured embedder (Voyage when VOYAGE_API_KEY is set), and deleted afterwards.
Fixture documents are restricted by email (document_permissions), so the access checks run without Hub tables.

Measured per query and in total:
  routing      needs_knowledge() agrees with the expected route (retrieve / live / none)
  recall@K     share of the expected documents in the final results
  precision    share of final results coming from expected documents (queries with expectations)
  exposure     forbidden documents returned: must be 0
  empty        queries with nothing relevant must return nothing
  latency      milliseconds per search; context tokens per search
"""

from __future__ import annotations

import asyncio
import statistics
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from kohda.rag.access import Scope
from kohda.rag.config import rag_settings
from kohda.rag.embeddings import embedder
from kohda.rag.ingestion.indexing import Indexer
from kohda.rag.ingestion.sources import SourceDoc, skills_docs
from kohda.rag.retrieval import Retriever, needs_knowledge
from kohda.rag.store import Filters, RagStore

ORG = "kohda-eval"


def load(path: str | None) -> dict:
    text = Path(path).read_text() if path else resources.files("kohda.rag.evaluation").joinpath("queries.yaml").read_text()
    return yaml.safe_load(text)


async def run(store: RagStore, path: str | None = None, provider: Any = "default", keep: bool = False, pace: float = 0.0) -> dict:
    data = load(path)
    prov = embedder() if provider == "default" else provider
    indexer = Indexer(store, store.pool, prov)
    kb = await store.ensure_kb(ORG, "eval", "Evaluation", "application")
    tech_kb = await store.ensure_kb(ORG, "eval-technical", "Evaluation (technical)", "technical", configuration={"roles": ["admin"]})
    src = await store.ensure_source(ORG, kb, "eval", "Evaluation fixtures", "eval")
    tech_src = await store.ensure_source(ORG, tech_kb, "eval", "Evaluation code", "eval-code")
    ident_of: dict[str, str] = {}
    tokens = 0
    try:
        async for d in skills_docs({}):
            o = await indexer.ingest(ORG, src, d)
            tokens += o.tokens
            if o.document_id:
                ident_of[o.document_id] = d.identifier
        for f in data["fixtures"]:
            doc = SourceDoc(identifier=f["id"], title=f["title"], document_type=f["type"], text=f["text"], metadata=f.get("metadata") or {},
                            visibility=f.get("visibility", "org"), permissions=[("email", e) for e in f.get("allow", [])])
            o = await indexer.ingest(ORG, tech_src if f.get("visibility") == "technical" else src, doc)
            tokens += o.tokens
            if o.document_id:
                ident_of[o.document_id] = f["id"]
        # The technical scope needs the switch on for the run; it is restored after.
        s = rag_settings()
        was = s.technical_index_enabled
        object.__setattr__(s, "technical_index_enabled", True)
        retriever = Retriever(store, prov)
        rows = []
        for n, q in enumerate(data["queries"]):
            if pace and n:
                await asyncio.sleep(pace)  # Voyage's reduced tier: 3 requests a minute
            person = data["people"][q["as"]]
            scope = Scope(ORG, f"eval-{q['as']}", person["email"], person["role"], person["role"] in ("admin", "ops"), person["role"] == "admin")
            routed = "retrieve" if needs_knowledge(q["q"]) else ("none" if q["route"] == "none" else "live")
            route_ok = routed == q["route"] or (q["route"] == "live" and routed == "none")
            res = await retriever.search(scope, q["q"], filters=Filters(category=q.get("category")), strategy="eval", log=False)
            got = [ident_of.get(h.row["document_id"], h.row["document_id"]) for h in res.hits]
            got_docs = list(dict.fromkeys(got))
            expect, forbid = q.get("expect") or [], q.get("forbid") or []
            recall = (sum(1 for e in expect if e in got_docs) / len(expect)) if expect else None
            precision = (sum(1 for g in got if g in expect) / len(got)) if expect and got else (0.0 if expect else None)
            exposed = [f for f in forbid if f in got_docs]
            rows.append({"id": q["id"], "query": q["q"], "as": q["as"], "route": q["route"], "routed": routed, "routeOk": route_ok,
                         "results": got_docs, "recall": recall, "precision": precision, "exposed": exposed,
                         "emptyOk": (not got_docs) if q.get("empty") else None, "ms": res.duration_ms, "contextTokens": res.context_tokens,
                         "error": res.error, "injectionFenced": ('<source id="S1">' in res.context) if q.get("injection") else None})
        object.__setattr__(s, "technical_index_enabled", was)
    finally:
        if not keep:  # --keep: leave the eval index for the next run (nothing re-embedded)
            await store._all(f"delete from {store.n.t('knowledge_bases')} where organization_id = %s", ORG)

    def mean(xs: list[float]) -> float | None:
        return round(statistics.mean(xs), 3) if xs else None

    lat = [r["ms"] for r in rows]
    summary = {
        "queries": len(rows), "embedder": getattr(prov, "model", "none (keyword only)"), "indexingTokens": tokens,
        "routingAccuracy": mean([1.0 if r["routeOk"] else 0.0 for r in rows]),
        "recallAtK": mean([r["recall"] for r in rows if r["recall"] is not None]),
        "precision": mean([r["precision"] for r in rows if r["precision"] is not None]),
        "unauthorizedExposures": sum(len(r["exposed"]) for r in rows),
        "emptyCorrect": f"{sum(1 for r in rows if r['emptyOk'])}/{sum(1 for r in rows if r['emptyOk'] is not None)}",
        "latencyMsMean": mean(lat), "latencyMsP95": sorted(lat)[max(0, int(len(lat) * 0.95) - 1)] if lat else None,
        "contextTokensMean": mean([r["contextTokens"] for r in rows if r["contextTokens"]]),
        "finalTopK": rag_settings().final_top_k, "minSimilarity": rag_settings().min_similarity,
    }
    lines = [f"Kohda RAG evaluation ({summary['embedder']}, top {summary['finalTopK']}, min similarity {summary['minSimilarity']})", ""]
    for r in rows:
        flag = "OK " if r["routeOk"] and not r["exposed"] and r["recall"] in (None, 1.0) and r["emptyOk"] in (None, True) else "!! "
        lines.append(f"{flag}{r['id']:>2} [{r['as']}] {r['query'][:60]:<60} route {r['routed']:<8} recall {r['recall'] if r['recall'] is not None else '-'}"
                     f"  results {', '.join(r['results'][:4]) or '-'}" + (f"  EXPOSED {r['exposed']}" if r["exposed"] else ""))
    lines += ["", *(f"{k}: {v}" for k, v in summary.items())]
    return {"summary": summary, "rows": rows, "summary_text": "\n".join(lines)}
