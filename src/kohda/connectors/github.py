"""GitHub: read the person's repositories, code, issues and pull requests through GitHub's REST API (GET), and after Confirm
open, change and comment on issues. Code is changed only by coding tasks (kohda/coding), with their plan and preview."""

from __future__ import annotations

import base64
import re
from typing import Any

from kohda.connectors import rest
from kohda.connectors.http import ToolError, call, fail, text

API = "https://api.github.com"
ALLOWED = re.compile(r"^/(user(/repos|/orgs)?|users/[^/]+(/repos)?|orgs/[^/]+(/repos)?|repos/[^/]+/[^/]+(/.*)?|search/"
                     r"(repositories|code|issues|commits)|notifications)(\?.*)?$")

ACTIONS = {
    "Open an issue": rest.Action("POST", "/repos/{owner}/{repo}/issues", ("title", "body", "labels", "assignees"), ("title",)),
    "Change an issue": rest.Action("PATCH", "/repos/{owner}/{repo}/issues/{number}", ("title", "body", "state", "labels", "assignees"),
                                   hint="state: open or closed. labels and assignees replace the ones it has."),
    "Comment": rest.Action("POST", "/repos/{owner}/{repo}/issues/{number}/comments", ("body",), ("body",),
                           "On an issue or a pull request (its number)."),
}

TOOLS: list[dict[str, Any]] = [
    rest.tool("github_change", "GitHub", ACTIONS, "It can't change code: that is a coding task. "),
    {
        "name": "github_get",
        "description": "Read from the person's GitHub (as them): a GET on GitHub's REST API. Useful paths: "
        "/user/repos?sort=updated&per_page=30 · /repos/{owner}/{repo} · /repos/{owner}/{repo}/contents/{path}?ref={branch} "
        "(a folder lists files; a file comes back as its text) · /repos/{owner}/{repo}/issues?state=open · "
        "/repos/{owner}/{repo}/pulls · /repos/{owner}/{repo}/pulls/{n}/files · /repos/{owner}/{repo}/commits?per_page=20 · "
        "/search/code?q=WORDS+repo:{owner}/{repo} · /search/issues?q=… · /notifications.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string", "description": "Path (and query) after https://api.github.com"}},
                         "required": ["path"]},
    },
]


def _slim(value: Any) -> Any:
    """GitHub's answers carry many *_url fields: leave them out, so more of what matters fits."""
    if isinstance(value, list):
        return [_slim(v) for v in value]
    if isinstance(value, dict):
        return {k: _slim(v) for k, v in value.items() if not (k.endswith("_url") and k != "html_url") and k not in ("_links", "node_id")}
    return value


async def github_get(caller: Any, args: dict) -> str:
    path = str(args.get("path") or "").strip()
    if not ALLOWED.match(path) or ".." in path:
        raise ToolError("That GitHub path isn't one Kohda reads. Use the paths listed in github_get's description.")
    res = await call(caller, "github", "GET", f"{API}{path}")
    if res.status_code == 404:
        raise ToolError("GitHub says that doesn't exist, or this connection can't see it (a private repo of another "
                        "account or organization the person hasn't given access).")
    if res.status_code != 200:
        raise fail(res, "Reading GitHub")
    body = res.json()
    if isinstance(body, dict) and body.get("type") == "file" and body.get("encoding") == "base64":
        raw = base64.b64decode(body.get("content") or "")
        if b"\0" in raw[:4000]:
            return f"{body.get('path')} is a binary file ({body.get('size')} bytes)."
        return text(f"# {body.get('path')} ({body.get('size')} bytes)\n\n{raw.decode('utf-8', 'replace')}")
    return text(_slim(body))


READS = {"github_get": github_get}
CHANGES = {"github_change": rest.change("github", lambda: API, ACTIONS, "Change something on GitHub")}
