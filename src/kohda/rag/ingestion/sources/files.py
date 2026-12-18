"""docs: Markdown/text/PDF files under RAG_DOCS_PATHS. code: files under RAG_TECHNICAL_PATHS (admins only), never
.env, keys, dependencies, builds or binaries; lines that look like secrets are redacted."""

from __future__ import annotations

import asyncio
import fnmatch
import io
import re
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

from kohda.core.config import HOME
from kohda.rag.config import rag_settings
from kohda.rag.ingestion.sources.base import SourceDoc

REPO_ROOT = HOME.parent  # the folder holding kohda/, backend/ and frontend/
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
