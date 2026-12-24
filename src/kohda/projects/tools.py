"""Kohda's tools in a project chat: search the project's code, list a folder, read a file. They read the copy saved at
onboarding (the keyword index and the stored files), never GitHub, so every member can use them and nothing waits."""

from __future__ import annotations

import re
from typing import Any

from kohda.projects.repository import ProjectRepo

NAMES = ("project_search", "project_list", "project_read")
WINDOW = 400  # lines per project_read
SEARCH_HITS = 12
EXCERPT_LINES = 6
MAX_CHARS = 60_000

TOOLS: list[dict[str, Any]] = [
    {
        "name": "project_search",
        "description": "Search this project's code and docs by words or names (a feature, route, table, function, words on a "
        "screen). Returns the best-matching pieces with file, lines and an excerpt. Then read the files with project_read.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Words or names, e.g. 'sign in session cookie' or 'createTask'"},
        }, "required": ["query"]},
    },
    {
        "name": "project_list",
        "description": "List the files and folders in one folder of this project (path '' for the top).",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Folder path, e.g. src/routes"},
        }},
    },
    {
        "name": "project_read",
        "description": f"Read a file of this project with line numbers, {WINDOW} lines at a time (start_line for more).",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "File path, e.g. src/routes/tasks.ts"},
            "start_line": {"type": "integer", "minimum": 1, "description": "First line to show (default 1)"},
        }, "required": ["path"]},
    },
]

STOP = {"the", "a", "an", "and", "or", "of", "in", "on", "to", "for", "is", "are", "how", "where", "what", "does", "do", "with",
        "it", "this", "that", "be", "by", "from", "at", "as", "which", "who", "why", "when", "can", "i", "we", "you"}


def terms_of(query: str) -> list[str]:
    words: list[str] = []
    for token in re.findall(r"[A-Za-z0-9_]+", query):
        parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", token)
        words += [token.lower(), *(p.lower() for p in parts if len(parts) > 1)]
    return [w for w in dict.fromkeys(words) if w not in STOP and len(w) > 1][:20]


def _fence(path: str) -> str:
    return path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""


async def search(repo: ProjectRepo, project_id: str, query: str) -> str:
    terms = terms_of(query)
    if not terms:
        return "Give some words or a name to search for."
    hits = await repo.search(project_id, terms, SEARCH_HITS)
    if not hits:
        return f"Nothing in this project matches '{query}'. Try other words, a shorter name, or project_list to look around."
    out = [f"{len(hits)} match(es) for '{query}' (best first):"]
    files: dict[str, list[str]] = {}
    for h in hits:
        if h.path not in files:
            row = await repo.file(project_id, h.path)
            files[h.path] = row.content.split("\n") if row else []
        lines = files[h.path]
        # the excerpt: the lines of this piece that hold the words, else its first lines
        wanted = [i for i in range(h.start_line - 1, min(h.end_line, len(lines))) if any(t in lines[i].lower() for t in terms)]
        show = (wanted or list(range(h.start_line - 1, min(h.end_line, len(lines)))))[:EXCERPT_LINES]
        excerpt = "\n".join(f"{i + 1:>5}  {lines[i][:200]}" for i in show)
        label = f" · {h.symbol}" if h.symbol else ""
        out.append(f"\n## {h.path} (lines {h.start_line}-{h.end_line}{label})\n```{_fence(h.path)}\n{excerpt}\n```")
    return "\n".join(out)[:MAX_CHARS]


async def list_folder(repo: ProjectRepo, project_id: str, folder: str) -> str:
    folder = folder.strip().strip("/")
    if ".." in folder.split("/"):
        return "Give a folder path inside the project."
    prefix = f"{folder}/" if folder else ""
    entries: dict[str, int] = {}
    folders: dict[str, int] = {}
    for path, size in await repo.paths(project_id):
        if not path.startswith(prefix):
            continue
        rest = path[len(prefix):]
        if "/" in rest:
            name = rest.split("/", 1)[0]
            folders[name] = folders.get(name, 0) + 1
        else:
            entries[rest] = size
    if not entries and not folders:
        return f"No folder '{folder}' in this project (or it holds no files Kohda kept). Use project_list with path ''."
    lines = [f"{folder or '(top)'}:"]
    lines += [f"  {name}/  ({n} file{'s' if n != 1 else ''})" for name, n in sorted(folders.items())]
    lines += [f"  {name}  ({size:,} bytes)" for name, size in sorted(entries.items())]
    return "\n".join(lines)[:MAX_CHARS]


async def read(repo: ProjectRepo, project_id: str, path: str, start_line: int) -> str:
    path = path.strip().strip("/")
    row = await repo.file(project_id, path)
    if not row:
        return f"No file '{path}' in this project (or Kohda didn't keep it: secrets, builds and binaries never are). Use project_search or project_list."
    lines = row.content.split("\n")
    start = max(1, start_line)
    if start > len(lines):
        return f"{path} has only {len(lines)} lines."
    end = min(len(lines), start + WINDOW - 1)
    shown = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, end + 1))
    more = f"\n… more below: project_read with start_line {end + 1}." if end < len(lines) else ""
    return f"# {path} (lines {start}-{end} of {len(lines)})\n```{_fence(path)}\n{shown}\n```{more}"[:MAX_CHARS]


async def run_tool(repo: ProjectRepo, project_id: str, name: str, args: dict) -> tuple[str, bool]:
    """(text for the model, failed?). Never raises."""
    try:
        if name == "project_search":
            return await search(repo, project_id, str(args.get("query", ""))), False
        if name == "project_list":
            return await list_folder(repo, project_id, str(args.get("path", ""))), False
        if name == "project_read":
            return await read(repo, project_id, str(args.get("path", "")), int(args.get("start_line") or 1)), False
    except (ValueError, TypeError):
        return "Bad input: check path and start_line.", True
    return f"Unknown tool {name}.", True
