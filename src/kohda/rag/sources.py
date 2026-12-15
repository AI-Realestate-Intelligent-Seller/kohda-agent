"""Where knowledge comes from. Each connector yields SourceDocs: stable identity, text, metadata and who may read it.

Only explicit allowlists are read:
  skills               the agent folder: skills/*.md bodies (how each area of the app works) and the AGENT.md sections
                       listed under rag_sections. Staff-only skills stay staff-only.
  docs                 Markdown/text/PDF files under RAG_DOCS_PATHS (empty by default)
  code                 files under RAG_TECHNICAL_PATHS, only with RAG_TECHNICAL_INDEX_ENABLED; admins only; never .env,
                       keys, dependencies, builds or binaries; lines that look like secrets are redacted
  hub_cma              published (and superseded) CMA Builder reports: the written analysis, not seller contact details
  hub_listing_events   each listing's showing feedback and activity notes, as one document per listing
  hub_listing_plans    finished neighborhood and marketing plans
  hub_email_templates  email templates the team approved (status 'team')
  upload               documents an admin uploads in the Knowledge admin page

Hub records are readable only by people who can see that listing in the Hub (checked live, see access.py). Nothing is
read from tables not listed here, and no seller phone numbers or emails are put into documents.
"""

from __future__ import annotations

import asyncio
import fnmatch
import io
import re
import subprocess
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import HOME
from ..skills import load_all
from .config import rag_settings

REPO_ROOT = HOME.parent  # the folder holding kohda/, backend/ and frontend/


@dataclass
class SourceDoc:
    identifier: str
    title: str
    document_type: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    visibility: str = "org"
    source_url: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    permissions: list[tuple[str, str]] = field(default_factory=list)
    pages: list[str] | None = None


# ---------------------------------------------------------------- built-in source definitions

BUILTIN = [
    # (kb slug, kb name, category, kb configuration, source type, source name, reference, needs)
    ("hub-help", "Hub help", "application", {}, "skills", "Kohda skill guides and Hub pages", "agent-folder", None),
    ("hub-docs", "Hub documentation", "application", {}, "docs", "Approved documentation files", "docs-paths", "docs"),
    ("listings", "Listings knowledge", "listings", {}, "hub_listing_events", "Showing feedback and listing activity", "public.listing_events", "hub"),
    ("cma", "CMA reports", "cma", {}, "hub_cma", "Published CMA Builder reports", "public.cma_reports", "hub"),
    ("marketing", "Marketing", "marketing", {}, "hub_listing_plans", "Neighborhood and marketing plans", "public.listing_plans", "hub"),
    ("marketing", "Marketing", "marketing", {}, "hub_email_templates", "Team-approved email templates", "public.email_templates", "hub"),
    ("technical", "Technical knowledge", "technical", {"roles": ["admin"]}, "code", "Approved repository paths", "technical-paths", "technical"),
    ("uploads", "Uploaded documents", "uploads", {}, "upload", "Documents uploaded by admins", "admin-upload", None),
]


# ---------------------------------------------------------------- the agent folder


def _sections(body: str) -> dict[str, str]:
    """Top-level (# ) sections of a Markdown body, by heading."""
    out: dict[str, str] = {}
    current = None
    for line in body.split("\n"):
        m = re.match(r"^#\s+(.+)$", line)
        if m:
            current = m.group(1).strip()
            out[current] = ""
        elif current:
            out[current] += line + "\n"
    return out


async def skills_docs(_: dict) -> AsyncIterator[SourceDoc]:
    agent, skills = load_all()
    for s in skills.values():
        # The endpoint list stays in the skill (it's what the tools enforce); the body explains the area.
        yield SourceDoc(identifier=f"skill:{s.name}", title=f"{agent.App} help: {s.title}", document_type="skill",
                        text=f"# {s.title}\n\n{s.description}\n\n{s.body}", metadata={"module": s.name, "origin": "kohda skill file"},
                        visibility="staff" if s.staff_only else "org")
    for title, text in _sections(agent.persona).items():
        if title in agent.rag_sections and text.strip():
            yield SourceDoc(identifier=f"agent:{title}", title=f"{agent.App}: {title}", document_type="skill",
                            text=f"# {title}\n\n{text.strip()}", metadata={"module": "navigation", "origin": "AGENT.md"})


# ---------------------------------------------------------------- files

TEXT_EXT = {".md", ".markdown", ".txt", ".rst"}
CODE_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".sql", ".yaml", ".yml", ".toml", ".css", ".md"}
EXCLUDE = ["*/.env", "*/.env.*", "*.env", "*/node_modules/*", "*/.venv/*", "*/dist/*", "*/build/*", "*/.git/*", "*/__pycache__/*",
           "*.pem", "*.key", "*.p12", "*.pfx", "*.lock", "*lock.json", "*.min.js", "*.map", "*/coverage/*", "*/.next/*",
           "*secret*", "*credential*", "*/migrations/meta/*", "*.snap", "*/zillow-shots/*", "*/broll-media/*", "*/reel-assets/*",
           "*/cma-export/*", "*/output*/*", "*/reports/*"]
SECRET_LINE = re.compile(
    r"(sk-ant-[\w-]{10,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[\w-]{10,}|ghp_\w{20,}|AIza[\w-]{30,}|pa-[\w-]{20,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?i:(password|passwd|secret|api_?key|token)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]))")
MAX_FILE_BYTES = 200_000


def excluded(rel: str) -> bool:
    p = "/" + rel
    return any(fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(rel, pat) for pat in EXCLUDE)


def redact(text: str) -> tuple[str, int]:
    """Lines that look like a credential are replaced. Returns (text, lines redacted)."""
    n = 0
    lines = []
    for line in text.split("\n"):
        if SECRET_LINE.search(line):
            n += 1
            lines.append("(line removed: it looked like a credential)")
        else:
            lines.append(line)
    return "\n".join(lines), n


def _files(paths: str, exts: set[str]) -> list[tuple[Path, str]]:
    out: dict[str, Path] = {}
    root = REPO_ROOT.resolve()
    for raw in [p.strip() for p in paths.split(",") if p.strip()]:
        base = (REPO_ROOT / raw).resolve()
        if root not in (base, *base.parents):  # never outside the repository folder
            continue
        found = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for f in found:
            rel = f.relative_to(root).as_posix()
            if f.is_file() and f.suffix.lower() in exts and not excluded(rel) and f.stat().st_size <= MAX_FILE_BYTES:
                out[rel] = f
    return sorted((p, rel) for rel, p in out.items())


def pdf_pages(data: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return [(page.extract_text() or "") for page in reader.pages]


def _revision(path: Path) -> str | None:
    """The commit of the repository the file is in (kohda/, backend/ and frontend/ are separate repositories)."""
    try:
        out = subprocess.run(["git", "-C", str(path.parent), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=False)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


async def docs_files(_: dict) -> AsyncIterator[SourceDoc]:
    for path, rel in _files(rag_settings().docs_paths, TEXT_EXT | {".pdf"}):
        if path.suffix.lower() == ".pdf":
            pages = await asyncio.to_thread(pdf_pages, path.read_bytes())
            text = "\n\n".join(pages)
            yield SourceDoc(identifier=rel, title=path.stem, document_type="pdf", text=text, pages=pages, metadata={"path": rel})
        else:
            text, _ = redact(path.read_text(encoding="utf-8", errors="replace"))
            yield SourceDoc(identifier=rel, title=_md_title(text) or path.stem, document_type="markdown", text=text, metadata={"path": rel})


def _md_title(text: str) -> str | None:
    m = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    return m.group(1).strip()[:200] if m else None


async def code_files(_: dict) -> AsyncIterator[SourceDoc]:
    if not rag_settings().technical_index_enabled:
        return
    revisions: dict[Path, str | None] = {}
    for path, rel in _files(rag_settings().technical_paths, CODE_EXT):
        top = REPO_ROOT / rel.split("/", 1)[0]
        if top not in revisions:
            revisions[top] = _revision(path)
        raw = path.read_text(encoding="utf-8", errors="replace")
        if "PRIVATE KEY-----" in raw:
            continue
        text, removed = redact(raw)
        parts = rel.split("/")
        module = parts[3] if len(parts) > 3 and parts[2] == "modules" else "/".join(parts[:2])
        yield SourceDoc(identifier=rel, title=rel, document_type="markdown" if path.suffix == ".md" else "code", text=text,
                        visibility="technical", source_url=None,
                        metadata={"path": rel, "repository": parts[0], "revision": revisions[top], "module": module,
                                  "language": path.suffix.lstrip("."), "redacted_lines": removed, "origin": "repository file"})


# ---------------------------------------------------------------- Hub records (read from the Hub's own tables)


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

CONNECTORS = {"skills": skills_docs, "docs": docs_files, "code": code_files, "hub_cma": hub_cma,
              "hub_listing_events": hub_listing_events, "hub_listing_plans": hub_listing_plans, "hub_email_templates": hub_email_templates}
FILE_SOURCES = {"skills", "docs", "code"}  # always read whole (no 'since'); deletions found by comparing identities


async def current_ids(pool: Any, source_type: str) -> set[str] | None:
    sql = CURRENT_IDS.get(source_type)
    if not sql:
        return None
    async with pool.connection() as conn:
        cur = await conn.execute(sql)
        return {(r[next(iter(r))] if isinstance(r, dict) else r[0]) for r in await cur.fetchall()}
