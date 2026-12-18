"""Reading the code on GitHub, for admins: Kohda answers questions about how the Hub (and Kohda itself) is built.

  code_search  find files: GitHub code search, plus file paths that match (always works, even when search doesn't)
  code_list    the files and folders in a folder
  code_read    a file, with line numbers, a window at a time

Read only, always: changes to the code go through the Coding desk (plan → build → checks → an admin taps Approve).
Only the repositories in KOHDA_GITHUB_REPOS, on KOHDA_GITHUB_BRANCH, whatever else the token can see. Never .env
files, keys, dependencies or builds (core/secrets.py), and lines that look like a credential are removed. Admins
only (the person asking), in any channel, shared Slack channels included.
"""

from __future__ import annotations

import base64
import logging
import time
from typing import Any
from urllib.parse import quote

import httpx

from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.secrets import excluded, redact
from kohda.core.trace import traced

log = logging.getLogger("kohda.code")
CODE_TOOLS = ("code_search", "code_list", "code_read")
WINDOW = 400  # lines per code_read
MAX_CHARS = 60_000
MAX_FILE_BYTES = 1_000_000
TREE_SECONDS = 300
_client: httpx.AsyncClient | None = None
_trees: dict[str, tuple[float, list[dict]]] = {}


class CodeError(Exception):
    """A sentence for the model: what went wrong and what to do."""


def repos() -> dict[str, str]:
    """{"kohda": "owner/kohda-agent", …} from KOHDA_GITHUB_REPOS."""
    out = {}
    for part in settings().github_repos.split(","):
        name, _, full = part.strip().partition("=")
        if name.strip() and "/" in full:
            out[name.strip()] = full.strip()
    return out


def enabled() -> bool:
    return bool(settings().github_token and repos())


def allowed(caller: Caller) -> bool:
    """When the person asking is an admin, wherever they ask (a shared Slack channel too: code isn't private)."""
    return enabled() and caller.is_admin


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0), follow_redirects=True)
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def _headers(accept: str = "application/vnd.github+json") -> dict[str, str]:
    return {"Authorization": f"Bearer {settings().github_token}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}


async def _get(url: str, params: dict | None = None, accept: str = "application/vnd.github+json") -> httpx.Response:
    began = time.perf_counter()
    try:
        res = await client().get(settings().github_api.rstrip("/") + url, params=params, headers=_headers(accept))
    except httpx.HTTPError as error:
        raise CodeError(f"GitHub couldn't be reached ({error.__class__.__name__}). Try again in a minute.") from error
    log.info("github GET %s → %s  %.0f ms", url.split("?")[0], res.status_code, (time.perf_counter() - began) * 1000)
    if res.status_code == 401:
        raise CodeError("GitHub refused Kohda's token (KOHDA_GITHUB_TOKEN is wrong or expired). Tell the admin.")
    if res.status_code == 403 and res.headers.get("x-ratelimit-remaining") == "0":
        raise CodeError("GitHub's rate limit was reached. Try again in a minute.")
    if res.status_code in (403, 404):
        raise CodeError("Not found, or Kohda's token can't see it. Check the repository and path (use code_list).")
    if res.status_code >= 400:
        raise CodeError(f"GitHub answered {res.status_code}.")
    return res


def _repo(name: str) -> str:
    known = repos()
    if name not in known:
        raise CodeError(f"Unknown repository '{name}'. Use one of: {', '.join(known)}.")
    return known[name]


def _clean(path: str) -> str:
    path = "/".join(p for p in str(path or "").strip().split("/") if p and p != ".")
    if ".." in path.split("/"):
        raise CodeError("Paths can't go up a folder (..).")
    return path


async def tree(name: str) -> list[dict]:
    """Every file in the repository on the branch (cached for a few minutes), secrets and builds left out."""
    full = _repo(name)
    hit = _trees.get(full)
    if hit and time.monotonic() - hit[0] < TREE_SECONDS:
        return hit[1]
    res = await _get(f"/repos/{full}/git/trees/{quote(settings().github_branch, safe='')}", {"recursive": "1"})
    files = [{"path": t["path"], "size": t.get("size", 0)} for t in res.json().get("tree", [])
             if t.get("type") == "blob" and not excluded(t["path"])]
    _trees[full] = (time.monotonic(), files)
    return files


# ---------------------------------------------------------------- the three tools


@traced(what="find files in the code: GitHub code search, plus paths that match")
async def search(query: str, repo: str | None = None) -> str:
    query = " ".join(str(query or "").split())[:200]
    if len(query) < 2:
        raise CodeError("Give a search of at least 2 characters.")
    names = [repo] if repo else list(repos())
    fulls = [_repo(n) for n in names]
    by_full = {v: k for k, v in repos().items()}
    lines: list[str] = []
    seen: set[str] = set()
    try:  # code search knows the contents, but only indexes the default branch
        q = query + " " + " ".join(f"repo:{f}" for f in fulls)
        res = await _get("/search/code", {"q": q, "per_page": "20"}, accept="application/vnd.github.text-match+json")
        for item in res.json().get("items", []):
            name = by_full.get(item.get("repository", {}).get("full_name", ""), "?")
            path = item.get("path", "")
            if excluded(path) or f"{name}:{path}" in seen:
                continue
            seen.add(f"{name}:{path}")
            bits = [redact(" ".join(m.get("fragment", "").split()))[0][:200] for m in item.get("text_matches", [])[:2]]
            lines.append(f"- {name}: {path}" + "".join(f"\n    … {b}" for b in bits if b))
    except CodeError as error:
        lines.append(f"(Code search didn't work: {error} File names only below.)")
    words = [w.lower() for w in query.replace("/", " ").split() if len(w) > 1]
    paths = []
    for name in names:  # file names that match every word: finds files code search misses
        for f in await tree(name):
            p = f["path"].lower()
            if f"{name}:{f['path']}" not in seen and all(w in p for w in words):
                paths.append(f"- {name}: {f['path']}")
    if paths:
        lines.append("File names that match:" if lines else "")
        lines += paths[:30]
    found = [line for line in lines if line]
    return "\n".join(found) if found else f"Nothing found for '{query}'. Try other words, or code_list a folder."


@traced(what="the files and folders in one folder of a repository")
async def list_folder(repo: str, path: str = "") -> str:
    path = _clean(path)
    files = await tree(repo)
    prefix = path + "/" if path else ""
    if path and any(f["path"] == path for f in files):
        return f"{path} is a file: use code_read."
    folders: set[str] = set()
    names: list[str] = []
    for f in files:
        if not f["path"].startswith(prefix):
            continue
        rest = f["path"][len(prefix):]
        if "/" in rest:
            folders.add(rest.split("/", 1)[0] + "/")
        else:
            names.append(f"{rest} ({f['size']:,} bytes)")
    if not folders and not names:
        return f"No folder '{path}' in {repo} (or nothing in it Kohda may read)."
    return f"{repo}:{path or '/'}\n" + "\n".join(sorted(folders) + sorted(names))


@traced(what="one file from a repository, with line numbers, a window at a time")
async def read_file(repo: str, path: str, start_line: int = 1) -> str:
    path = _clean(path)
    if not path or excluded(path):
        raise CodeError("That file isn't readable: secrets, keys, dependencies and builds are never shown.")
    full = _repo(repo)
    res = await _get(f"/repos/{full}/contents/{quote(path)}", {"ref": settings().github_branch})
    data = res.json()
    if isinstance(data, list):
        return f"{path} is a folder: use code_list."
    if data.get("size", 0) > MAX_FILE_BYTES or data.get("encoding") != "base64":
        raise CodeError(f"{path} is too big to read here ({data.get('size', 0):,} bytes).")
    raw = base64.b64decode(data.get("content", ""))
    if b"\0" in raw[:8000]:
        raise CodeError(f"{path} isn't a text file.")
    text, removed = redact(raw.decode("utf-8", "replace"))
    all_lines = text.split("\n")
    start = max(1, int(start_line or 1))
    if start > len(all_lines):
        raise CodeError(f"{path} has only {len(all_lines)} lines.")
    shown, size = [], 0
    for i in range(start - 1, min(len(all_lines), start - 1 + WINDOW)):
        line = f"{i + 1:>5}  {all_lines[i]}"
        if size + len(line) > MAX_CHARS:
            break
        shown.append(line)
        size += len(line) + 1
    end = start + len(shown) - 1
    head = f"{repo}:{path} (branch {settings().github_branch}), lines {start}-{end} of {len(all_lines)}"
    more = f"\n… more below: code_read with start_line {end + 1}." if end < len(all_lines) else ""
    note = f"\n({removed} line(s) removed: they looked like credentials.)" if removed else ""
    return head + "\n" + "\n".join(shown) + more + note


async def run_tool(caller: Caller, name: str, args: dict) -> tuple[str, bool]:
    """(text for the model, failed?). Never raises."""
    if not allowed(caller):
        return "Reading the code is for admins only.", True
    try:
        if name == "code_search":
            return await search(str(args.get("query", "")), args.get("repo") or None), False
        if name == "code_list":
            return await list_folder(str(args.get("repo", "")), str(args.get("path", ""))), False
        if name == "code_read":
            return await read_file(str(args.get("repo", "")), str(args.get("path", "")), int(args.get("start_line") or 1)), False
    except CodeError as error:
        return str(error), True
    except (ValueError, TypeError):
        return "Bad input: check repo, path and start_line.", True
    return f"Unknown tool {name}.", True


def tools() -> list[dict[str, Any]]:
    names = list(repos())
    repo = {"type": "string", "enum": names, "description": "Which repository"}
    return [
        {
            "name": "code_search",
            "description": "Find where something is in the code (a feature, page, route, table, function or words on a "
            "screen). Returns matching files with short excerpts, and file names that match. Then read the files.",
            "input_schema": {"type": "object", "properties": {
                "query": {"type": "string", "description": "Words or a name to find, e.g. 'open house sign-in' or 'createThread'"},
                "repo": {**repo, "description": "Only this repository (default: all of them)"},
            }, "required": ["query"]},
        },
        {
            "name": "code_list",
            "description": "List the files and folders in a folder of a repository (path '' for the top).",
            "input_schema": {"type": "object", "properties": {
                "repo": repo, "path": {"type": "string", "description": "Folder path, e.g. src/modules/listings"},
            }, "required": ["repo"]},
        },
        {
            "name": "code_read",
            "description": f"Read a file, with line numbers, {WINDOW} lines at a time (start_line for more).",
            "input_schema": {"type": "object", "properties": {
                "repo": repo, "path": {"type": "string", "description": "File path, e.g. src/modules/listings/listing.routes.ts"},
                "start_line": {"type": "integer", "minimum": 1, "description": "First line to show (default 1)"},
            }, "required": ["repo", "path"]},
        },
    ]
