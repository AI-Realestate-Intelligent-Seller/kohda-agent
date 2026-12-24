"""The keyword index: which files are kept (within the storage limit), and how each is cut into searchable pieces.

Code is cut at top-level definitions (functions, classes, routes), docs at headings, other files into windows; no piece
is longer than MAX_LINES. Each piece is indexed with its text plus its identifiers split into words (createThread →
create thread), so "create thread" finds createThread. The stored file text has credential-looking lines removed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from kohda.core.secrets import redact
from kohda.projects.mapper import RepoFile, RepoMap
from kohda.projects.models import Chunk, FileRow

MAX_LINES = 80
MIN_LINES = 15
MAX_TERMS = 60_000  # characters indexed per piece
DEFINITION = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:def|class|function\*?|interface|type|enum|struct|impl|trait|module|func|fn|"
    r"const|let|var|public|private|protected|static|@(?:app|router|\w+)\.\w+|model|create\s+table)\b", re.I)
SYMBOL = re.compile(r"(?:def|class|function\*?|interface|type|enum|struct|trait|module|func|fn|const|let|var|model|create\s+table"
                    r"(?:\s+if\s+not\s+exists)?)\s+([A-Za-z_$][\w$.]*)", re.I)
HEADING = re.compile(r"^#{1,4}\s+(.+)")
IDENT = re.compile(r"[A-Za-z_$][\w$]{2,}")


@dataclass
class Kept:
    files: list[FileRow] = field(default_factory=list)
    chunks: list[Chunk] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    redacted_lines: int = 0

    @property
    def bytes(self) -> int:
        return sum(f.size for f in self.files)


def split_words(text: str) -> str:
    """The identifiers that hide words (camelCase, PascalCase, snake_case, kebab-case), as those words."""
    out = []
    for ident in set(IDENT.findall(text)):
        parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", ident)
        if len(parts) > 1:
            out.append(" ".join(p.lower() for p in parts))
    return " ".join(out)


def priority(f: RepoFile) -> tuple:
    """Kept first when space runs out: docs and code over config, app code over tests and generated, shallow first."""
    kind = {"doc": 0, "code": 0, "config": 1}[f.kind]
    return (f.is_generated, f.is_test, kind, f.path.count("/"), f.size)


def chunk_file(path: str, text: str, kind: str) -> list[Chunk]:
    lines = text.split("\n")
    starts = [0]
    for i, line in enumerate(lines):
        if i == 0:
            continue
        boundary = (kind == "doc" and HEADING.match(line)) or (kind == "code" and DEFINITION.match(line))
        if boundary and i - starts[-1] >= MIN_LINES:
            starts.append(i)
    pieces: list[tuple[int, int]] = []
    for a, b in zip(starts, [*starts[1:], len(lines)], strict=True):
        while b - a > MAX_LINES:
            pieces.append((a, a + MAX_LINES))
            a += MAX_LINES - 10  # windows overlap a little, so nothing is cut off at the edge
        if b > a:
            pieces.append((a, b))
    out = []
    for a, b in pieces:
        body = "\n".join(lines[a:b])
        if not body.strip():
            continue
        symbol = ""
        heading = next((HEADING.match(x) for x in lines[a:b] if HEADING.match(x)), None) if kind == "doc" else None
        if heading:
            symbol = heading.group(1).strip()[:120]
        elif kind == "code":
            found = SYMBOL.search(body)
            symbol = found.group(1)[:120] if found else ""
        terms = f"{body[:MAX_TERMS]} {split_words(body[:MAX_TERMS])}"
        out.append(Chunk(path=path, start_line=a + 1, end_line=b, kind=kind, symbol=symbol, terms=terms))  # type: ignore[arg-type]
    return out


def build(repo: RepoMap, limit_bytes: int) -> Kept:
    kept = Kept()
    used = 0
    for f in sorted(repo.files, key=priority):
        if used + f.size > limit_bytes:
            kept.left_out.append(f.path)
            continue
        try:
            raw = (repo.root / f.path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        text, removed = redact(raw)
        kept.redacted_lines += removed
        used += f.size
        kept.files.append(FileRow(path=f.path, language=f.language, size=f.size, lines=text.count("\n") + 1, content=text))
        kept.chunks += chunk_file(f.path, text, f.kind)
    return kept


def read_text(root: Path, path: str) -> str:
    raw = (root / path).read_text(encoding="utf-8", errors="replace")
    return redact(raw)[0]
