"""Splitting documents into chunks, and the context line each chunk carries.

Strategies (by document_type):
  prose     Markdown, skills, docs, procedures, PDFs, uploads: split at headings, then packed paragraph by paragraph
  code      source files: split at top-level functions, classes and exported constants, then packed
  record    Hub records (CMA reports, feedback, marketing plans, templates): one "Field: value" block per section

Chunks aim at RAG_CHUNK_SIZE tokens with RAG_CHUNK_OVERLAP tokens carried over from the previous chunk of the same
section. Token counts are estimated (about 4 characters a token).

Each chunk keeps the source's own words in `content`. `contextual_content` adds a generated header made only from the
document's metadata (title, section, property, report version, source, date), so "The recommended list price is
$425,000." is found and understood as belonging to that property's CMA version 3. No model call is made per chunk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .embeddings import estimate_tokens

CODE_TYPES = {"code"}
RECORD_TYPES = {"cma_report", "listing_feedback", "marketing_plan", "email_template"}

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
CODE_BOUNDARY = re.compile(
    r"^(?:(?:export\s+)?(?:default\s+)?(?:async\s+)?function\b|(?:export\s+)?(?:abstract\s+)?class\b|export\s+(?:const|let|type|interface|enum)\b"
    r"|(?:async\s+)?def\s|class\s|@\w|[A-Za-z_]\w*\s*=\s*(?:\(|async|function|Router|z\.))")


@dataclass
class Chunk:
    index: int
    content: str
    section_title: str | None
    token_count: int
    page_number: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Section:
    title: str | None
    text: str
    page: int | None = None


def normalize(text: str) -> str:
    """Plain, stable text: unified newlines, no trailing spaces, no runs of blank lines, no NUL characters."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def strip_markdown_noise(text: str) -> str:
    """Drops what never helps an answer: HTML comments, image tags, and long base64 blobs."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    return re.sub(r"[A-Za-z0-9+/=]{300,}", "(data omitted)", text)


def _markdown_sections(text: str) -> list[Section]:
    sections: list[Section] = []
    path: list[str] = []
    lines: list[str] = []
    fenced = False

    def flush() -> None:
        body = "\n".join(lines).strip()
        if body:
            sections.append(Section(" › ".join(path) or None, body))
        lines.clear()

    for line in text.split("\n"):
        if line.strip().startswith("```"):
            fenced = not fenced
        m = None if fenced else HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            path[:] = path[: level - 1] + [m.group(2).strip()]
            continue
        lines.append(line)
    flush()
    return sections


def _code_units(text: str) -> list[str]:
    """Top-level declarations, each with the comments right above it."""
    units: list[list[str]] = [[]]
    pending: list[str] = []
    for line in text.split("\n"):
        top = line[:1] not in (" ", "\t", "") and not line.startswith(("}", ")", "]"))
        if top and (line.lstrip().startswith(("//", "#", "/*", "*")) and not line.startswith("#!")):
            pending.append(line)
            continue
        if top and CODE_BOUNDARY.match(line) and any(x.strip() for x in units[-1]):
            units.append([])
        units[-1].extend(pending)
        pending = []
        units[-1].append(line)
    units[-1].extend(pending)
    return ["\n".join(u).strip("\n") for u in units if "".join(u).strip()]


def _unit_name(unit: str) -> str | None:
    for line in unit.split("\n"):
        m = re.match(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class|def|const|let|type|interface|enum)\s+([A-Za-z_]\w*)", line.strip())
        if m:
            return m.group(1)
    return None


def _split_long(text: str, size: int) -> list[str]:
    """A paragraph longer than a chunk: by sentences, then by lines, then hard cuts."""
    if estimate_tokens(text) <= size:
        return [text]
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text)
    if len(parts) == 1:
        parts = text.split("\n")
    out: list[str] = []
    cur = ""
    for p in parts:
        while estimate_tokens(p) > size:  # one enormous sentence or line
            cut = size * 4
            out.append((cur + " " + p[:cut]).strip() if cur else p[:cut])
            cur, p = "", p[cut:]
        if cur and estimate_tokens(cur + " " + p) > size:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip() if cur else p
    if cur:
        out.append(cur)
    return out


def _tail(text: str, tokens: int) -> str:
    """The last `tokens` worth of text, from a word boundary."""
    if tokens <= 0:
        return ""
    chars = tokens * 4
    if len(text) <= chars:
        return text
    cut = text[-chars:]
    space = cut.find(" ")
    return cut[space + 1:] if 0 <= space < 40 else cut


def _pack(blocks: list[str], size: int, overlap: int, joiner: str) -> list[str]:
    chunks: list[str] = []
    cur: list[str] = []
    tokens = 0
    for block in blocks:
        for piece in _split_long(block, size):
            n = estimate_tokens(piece)
            if cur and tokens + n > size:
                chunks.append(joiner.join(cur))
                carry = _tail(chunks[-1], overlap)
                cur, tokens = ([carry] if carry else []), estimate_tokens(carry) if carry else 0
            cur.append(piece)
            tokens += n
    if cur:
        text = joiner.join(cur)
        if not chunks or text.strip() != _tail(chunks[-1], overlap).strip():
            chunks.append(text)
    return chunks


def sections_of(text: str, document_type: str, pages: list[str] | None = None) -> list[Section]:
    if pages:  # PDFs: each page's text, headings found within
        out = []
        for n, page in enumerate(pages, 1):
            for s in _markdown_sections(normalize(page)):
                out.append(Section(s.title, s.text, n))
        return out
    if document_type in CODE_TYPES:
        return [Section(_unit_name(u), u) for u in _code_units(text)]
    return _markdown_sections(strip_markdown_noise(text))


def chunk(text: str, document_type: str, size: int, overlap: int, pages: list[str] | None = None) -> list[Chunk]:
    """The document's chunks, in order. Code keeps its line breaks; prose is packed paragraph by paragraph."""
    text = normalize(text)
    out: list[Chunk] = []
    if document_type in CODE_TYPES:
        units = sections_of(text, document_type)
        # Small neighbouring declarations share a chunk; each chunk is titled by the first one in it.
        group: list[Section] = []
        tokens = 0
        for unit in [*units, None]:
            n = estimate_tokens(unit.text) if unit else 0
            if group and (unit is None or tokens + n > size):
                body = "\n\n".join(g.text for g in group)
                names = [g.title for g in group if g.title]
                for piece in _pack([body], size, overlap, "\n") if estimate_tokens(body) > size else [body]:
                    out.append(Chunk(len(out), piece, ", ".join(names[:4]) or None, estimate_tokens(piece)))
                group, tokens = [], 0
            if unit:
                group.append(unit)
                tokens += n
        return out
    for s in sections_of(text, document_type, pages):
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", s.text) if p.strip()]
        for piece in _pack(paragraphs, size, overlap, "\n\n"):
            out.append(Chunk(len(out), piece, s.title, estimate_tokens(piece), s.page))
    return out


def context_header(doc: dict[str, Any], c: Chunk) -> str:
    """The generated line in front of a chunk (from metadata only). Marked so it's never mistaken for the source's words."""
    meta = doc.get("metadata") or {}
    parts = [f"Document: {doc['title']}"]
    kind = {"cma_report": "CMA report", "listing_feedback": "Listing activity and feedback", "marketing_plan": "Marketing plan",
            "email_template": "Approved email template", "skill": "Hub help", "markdown": "Documentation", "code": "Source code",
            "pdf": "PDF document", "text": "Document"}.get(doc.get("document_type", ""), doc.get("document_type", ""))
    if kind:
        parts.append(f"Type: {kind}")
    if meta.get("module"):
        parts.append(f"Module: {meta['module']}")
    if c.section_title:
        parts.append(f"Section: {c.section_title}")
    if meta.get("property"):
        parts.append(f"Property: {meta['property']}")
    if meta.get("mls_number"):
        parts.append(f"MLS: {meta['mls_number']}")
    if meta.get("report_version"):
        parts.append(f"Report version: {meta['report_version']}")
    if meta.get("path"):
        parts.append(f"File: {meta['path']}" + (f" @ {meta['revision'][:12]}" if meta.get("revision") else ""))
    if meta.get("date"):
        parts.append(f"Date: {meta['date']}")
    if c.page_number:
        parts.append(f"Page: {c.page_number}")
    return "[" + " | ".join(parts) + "]"


def contextual(doc: dict[str, Any], c: Chunk) -> str:
    return f"{context_header(doc, c)}\n{c.content}"
