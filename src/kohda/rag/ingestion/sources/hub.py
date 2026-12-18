"""The Hub's own records, read straight from its database: CMA reports, listing feedback and activity, marketing
plans and team email templates. Readable only by people who can see that listing in the Hub (checked live, see
rag/access.py); no seller phone numbers or emails are put into documents."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from kohda.rag.ingestion.sources.base import SourceDoc


def money(cents_or_dollars: Any, cents: bool = False) -> str | None:
    if cents_or_dollars is None:
        return None
    v = float(cents_or_dollars) / (100 if cents else 1)
    return f"${v:,.0f}"


def _when(v: Any) -> str | None:
    return v.date().isoformat() if isinstance(v, datetime) else (str(v)[:10] if v else None)


def _listing_doc(row: dict, **kw: Any) -> dict:
    """What every listing-bound document shares: tied to the listing, readable by whoever may see it now."""
    return {"entity_type": "listing", "entity_id": row["listing_id"], "visibility": "restricted",
            "permissions": [("listing", row["listing_id"])], **kw}


async def _rows(pool: Any, sql: str, *args: Any) -> list[dict]:
    async with pool.connection() as conn:
        cur = await conn.execute(sql, args)
        return list(await cur.fetchall())


def _since(cfg: dict) -> tuple[str, list[Any]]:
    since = cfg.get("since")
    return ("and greatest(x.updated_at, l.updated_at) > %s", [since]) if since else ("", [])


async def hub_cma(cfg: dict) -> AsyncIterator[SourceDoc]:
    extra, args = _since(cfg)
    rows = await _rows(cfg["pool"], f"""
        select x.id, x.listing_id, x.version, x.status, x.published_at, x.updated_at, x.analysis, x.content, x.override,
               x.asking_price_cents, l.address, l.mls_number, l.agent_name
        from public.cma_reports x join public.listings l on l.id = x.listing_id
        where x.status in ('published', 'superseded') {extra} order by x.id""", *args)
    for r in rows:
        c, a, o = r["content"] or {}, r["analysis"] or {}, r["override"] or {}
        rng = a.get("valueRange") or {}
        lines = [f"# CMA for {r['address']} (version {r['version']}, {r['status']})"]
        facts = [("Published", _when(r["published_at"])), ("Prepared by", r["agent_name"]),
                 ("List price when made", money(r["asking_price_cents"], cents=True)),
                 ("Estimated value", money(a.get("estimatedValue"))),
                 ("Value range", f"{money(rng.get('low'))} to {money(rng.get('high'))}" if rng.get("low") else None),
                 ("Agent's value override", f"{money(o.get('value'))} ({o.get('reason')})" if o.get("value") else None),
                 ("Recommended list price", money(c.get("recommendedListPrice"))),
                 ("Recommended range", f"{money(c.get('recommendedLow'))} to {money(c.get('recommendedHigh'))}" if c.get("recommendedLow") else None),
                 ("Sold to list ratio", f"{a['soldToListRatio']:.1%}" if isinstance(a.get("soldToListRatio"), (int, float)) else None),
                 ("Position of asking price", (a.get("subjectPositioning") or {}).get("position"))]
        lines.append("\n".join(f"- {k}: {v}" for k, v in facts if v))
        if a.get("method"):
            lines.append("## Valuation method\n" + "\n".join(f"- {m}" for m in a["method"] if isinstance(m, str)))
        for key, title in (("executiveSummary", "Executive summary"), ("propertyObservations", "Property observations"),
                           ("pricingRecommendation", "Pricing recommendation"), ("comparableNotes", "Comparable properties"),
                           ("marketingRecommendations", "Marketing recommendations")):
            if isinstance(c.get(key), str) and c[key].strip():
                lines.append(f"## {title}\n{c[key].strip()}")
        if a.get("warnings"):
            lines.append("## Data warnings\n" + "\n".join(f"- {w}" for w in a["warnings"] if isinstance(w, str)))
        yield SourceDoc(identifier=r["id"], title=f"CMA v{r['version']}: {r['address']}", document_type="cma_report", text="\n\n".join(lines),
                        source_url=f"/listings/{r['listing_id']}/cma",
                        metadata={"property": r["address"], "mls_number": r["mls_number"], "report_version": r["version"],
                                  "report_status": r["status"], "date": _when(r["published_at"]), "record": "cma_report"},
                        **_listing_doc(r))


async def hub_listing_events(cfg: dict) -> AsyncIterator[SourceDoc]:
    extra = "and (l.id in (select listing_id from public.listing_events where updated_at > %s) or l.updated_at > %s)" if cfg.get("since") else ""
    args = [cfg["since"], cfg["since"]] if cfg.get("since") else []
    listings = await _rows(cfg["pool"], f"select l.id as listing_id, l.address, l.mls_number, l.updated_at from public.listings l where true {extra} order by l.id", *args)
    for l in listings:
        events = await _rows(cfg["pool"], """select kind, status, title, body, interest, price_opinion, rating, "when", agent_only, source, created_at
            from public.listing_events where listing_id = %s and kind in ('feedback', 'showing', 'offer', 'update', 'price')
            order by created_at desc limit 200""", l["listing_id"])
        if not events:
            continue
        lines = [f"# Activity and feedback for {l['address']}"]
        for e in events:
            bits = [f"{e['kind']}", _when(e["created_at"]), e["status"]]
            head = f"## {e['title']} ({', '.join(b for b in bits if b)})"
            body = [e["body"] or ""] + [f"{k}: {v}" for k, v in (("Interest", e["interest"]), ("Price opinion", e["price_opinion"]),
                                                                   ("Rating", e["rating"]), ("When", e["when"]), ("Agent-only note", e["agent_only"])) if v]
            lines.append(head + "\n" + "\n".join(b for b in body if b))
        yield SourceDoc(identifier=f"listing:{l['listing_id']}", title=f"Feedback and activity: {l['address']}", document_type="listing_feedback",
                        text="\n\n".join(lines), source_url=f"/listings/{l['listing_id']}",
                        metadata={"property": l["address"], "mls_number": l["mls_number"], "date": _when(events[0]["created_at"]), "record": "listing_events"},
                        **_listing_doc(l))


def _flatten(value: Any, depth: int = 0) -> str:
    """A plan's JSON as readable Markdown."""
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            label = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(k)).replace("_", " ").capitalize()
            inner = _flatten(v, depth + 1)
            if inner:
                parts.append(f"{'#' * min(depth + 2, 6)} {label}\n{inner}" if isinstance(v, (dict, list)) else f"- {label}: {inner}")
        return "\n".join(parts)
    if isinstance(value, list):
        return "\n".join(f"- {_flatten(v, depth + 1)}" if not isinstance(v, (dict, list)) else _flatten(v, depth + 1) for v in value)
    return "" if value is None else str(value)


async def hub_listing_plans(cfg: dict) -> AsyncIterator[SourceDoc]:
    extra, args = _since(cfg)
    rows = await _rows(cfg["pool"], f"""select x.id, x.listing_id, x.plan, x.notes, x.neighborhood, x.finished_at, x.updated_at, l.address, l.mls_number
        from public.listing_plans x join public.listings l on l.id = x.listing_id where x.status = 'ready' and x.plan is not null {extra} order by x.id""", *args)
    for r in rows:
        text = f"# Marketing plan for {r['address']}\n\n" + (f"Agent's notes: {r['notes']}\n\n" if r["notes"] else "") + _flatten(r["plan"])
        yield SourceDoc(identifier=r["id"], title=f"Marketing plan: {r['address']}", document_type="marketing_plan", text=text,
                        source_url=f"/listings/{r['listing_id']}/plan",
                        metadata={"property": r["address"], "mls_number": r["mls_number"], "date": _when(r["finished_at"]), "record": "listing_plan"},
                        **_listing_doc(r))


async def hub_email_templates(cfg: dict) -> AsyncIterator[SourceDoc]:
    since = "and updated_at > %s" if cfg.get("since") else ""
    rows = await _rows(cfg["pool"], f"select id, title, segment, subject, body, updated_at from public.email_templates where status = 'team' {since} order by id",
                       *([cfg["since"]] if cfg.get("since") else []))
    for r in rows:
        yield SourceDoc(identifier=r["id"], title=f"Email template: {r['title']}", document_type="email_template",
                        text=f"# {r['title']}\n\nSegment: {r['segment']}\nSubject: {r['subject']}\n\n{r['body']}", source_url="/templates",
                        metadata={"module": "templates", "date": _when(r["updated_at"]), "record": "email_template"})


# Live identifiers, for removing knowledge whose record is gone (a cheap id-only query).
CURRENT_IDS = {
    "hub_cma": "select id from public.cma_reports where status in ('published', 'superseded')",
    "hub_listing_events": "select 'listing:' || id from public.listings l where exists (select 1 from public.listing_events e where e.listing_id = l.id)",
    "hub_listing_plans": "select id from public.listing_plans where status = 'ready' and plan is not null",
    "hub_email_templates": "select id from public.email_templates where status = 'team'",
}


async def current_ids(pool: Any, source_type: str) -> set[str] | None:
    sql = CURRENT_IDS.get(source_type)
    if not sql:
        return None
    async with pool.connection() as conn:
        cur = await conn.execute(sql)
        return {(r[next(iter(r))] if isinstance(r, dict) else r[0]) for r in await cur.fetchall()}
