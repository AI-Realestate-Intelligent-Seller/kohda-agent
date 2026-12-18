"""What Kohda never reads or shows from code and documents: secret files (.env, keys), dependencies and builds, and
lines that look like a credential. Used by the code index (rag/ingestion/sources/files.py) and by the code tools
(code/github.py)."""

from __future__ import annotations

import fnmatch
import re

EXCLUDE = ["*/.env", "*/.env.*", "*.env", "*/node_modules/*", "*/.venv/*", "*/dist/*", "*/build/*", "*/.git/*", "*/__pycache__/*",
           "*.pem", "*.key", "*.p12", "*.pfx", "*.lock", "*lock.json", "*.min.js", "*.map", "*/coverage/*", "*/.next/*",
           "*secret*", "*credential*", "*/migrations/meta/*", "*.snap", "*/zillow-shots/*", "*/broll-media/*", "*/reel-assets/*",
           "*/cma-export/*", "*/output*/*", "*/reports/*"]
SECRET_LINE = re.compile(
    r"(sk-ant-[\w-]{10,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[\w-]{10,}|ghp_\w{20,}|github_pat_\w{20,}|AIza[\w-]{30,}|pa-[\w-]{20,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?i:(password|passwd|secret|api_?key|token)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]))")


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
