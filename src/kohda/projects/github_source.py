"""GitHub, for onboarding: the person's repositories and branches (for the pickers), one repo's details, a branch to
its commit, and that commit's archive streamed to a file.

Every call is made as the person, with their own GitHub connection (connectors/http.call puts their token in the
header). The token goes only into request headers: never into a URL, a file, a log line or an error."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from kohda.connectors import http as connector_http
from kohda.connectors.http import ToolError
from kohda.core.caller import Caller

log = logging.getLogger("kohda.projects.github")
API = "https://api.github.com"
NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
PAGES = 3  # 100 a page: up to 300 repos or branches for the pickers


class SourceError(Exception):
    """What went wrong, said for the person. `code` is stable for the API."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class RepoRef:
    owner: str
    name: str
    branch: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class RepoInfo:
    full_name: str
    id: int
    private: bool
    default_branch: str
    description: str
    pushed_at: str | None
    homepage: str = ""


def parse_repo(text: str) -> RepoRef:
    """owner/name, a github.com link (with /tree/<branch> or .git), or git@github.com:owner/name.git → RepoRef."""
    raw = (text or "").strip()
    branch = None
    m = re.match(r"^git@github\.com:([^/]+)/(.+?)(?:\.git)?/?$", raw)
    if m:
        owner, name = m.group(1), m.group(2)
    else:
        m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/\s?#]+)/([^/\s?#]+)(?:/tree/([^?#]+))?/?(?:[?#].*)?$", raw)
        if m:
            owner, name, branch = m.group(1), m.group(2), m.group(3)
        else:
            m = re.match(r"^([^/\s]+)/([^/\s]+)$", raw)
            if not m:
                raise SourceError("bad_repo", "That isn't a GitHub repository. Use owner/name or the repository's GitHub link.")
            owner, name = m.group(1), m.group(2)
    name = name.removesuffix(".git")
    if not (NAME.match(owner) and NAME.match(name)) or ".." in owner + name:
        raise SourceError("bad_repo", "That isn't a GitHub repository. Use owner/name or the repository's GitHub link.")
    return RepoRef(owner, name, branch.strip("/") if branch else None)


def valid_branch(branch: str) -> bool:
    """Git's rules, enough to keep a branch name safe in a URL path."""
    return bool(branch) and len(branch) <= 250 and not re.search(r"(\.\.|[\s~^:?*\[\\]|@\{|//|^/|/$|\.lock$|^-)", branch)


def _info(body: dict) -> RepoInfo:
    return RepoInfo(full_name=body["full_name"], id=int(body["id"]), private=bool(body.get("private")),
                    default_branch=body.get("default_branch") or "main", description=body.get("description") or "",
                    pushed_at=body.get("pushed_at"), homepage=body.get("homepage") or "")


class GithubSource:
    """The real one. Tests give the runner a fake with the same methods."""

    async def _get(self, caller: Caller, path: str, **kw: Any) -> httpx.Response:
        try:
            return await connector_http.call(caller, "github", "GET", f"{API}{path}", **kw)
        except ToolError as e:
            text = str(e)
            if "isn't connected" in text or "connect again" in text.lower() or "no longer accepts" in text:
                raise SourceError("github_not_connected", "Connect GitHub first (Settings › App connections), then try again.", 409) from e
            raise SourceError("github_unreachable", text.replace(" (Offer connect_account.)", ""), 502) from e

    async def repos(self, caller: Caller, query: str = "") -> list[RepoInfo]:
        out: list[RepoInfo] = []
        for page in range(1, PAGES + 1):
            res = await self._get(caller, f"/user/repos?sort=pushed&per_page=100&page={page}"
                                          "&affiliation=owner,collaborator,organization_member")
            if res.status_code != 200:
                raise SourceError("github_error", f"GitHub didn't list your repositories (HTTP {res.status_code}).", 502)
            body = res.json()
            out += [_info(r) for r in body if isinstance(r, dict) and r.get("full_name")]
            if len(body) < 100:
                break
        q = query.strip().lower()
        return [r for r in out if q in r.full_name.lower()] if q else out

    async def repo(self, caller: Caller, ref: RepoRef) -> RepoInfo:
        res = await self._get(caller, f"/repos/{quote(ref.owner)}/{quote(ref.name)}")
        if res.status_code == 404:
            raise SourceError("repo_not_found", f"GitHub says {ref.full_name} doesn't exist, or your GitHub connection can't see "
                                                "it (a private repo of an account or organization that hasn't given Kohda access).", 404)
        if res.status_code != 200:
            raise SourceError("github_error", f"GitHub didn't answer for {ref.full_name} (HTTP {res.status_code}).", 502)
        return _info(res.json())

    async def branches(self, caller: Caller, ref: RepoRef, query: str = "") -> list[str]:
        out: list[str] = []
        for page in range(1, PAGES + 1):
            res = await self._get(caller, f"/repos/{quote(ref.owner)}/{quote(ref.name)}/branches?per_page=100&page={page}")
            if res.status_code == 404:
                raise SourceError("repo_not_found", f"Your GitHub connection can't see {ref.full_name}.", 404)
            if res.status_code != 200:
                raise SourceError("github_error", f"GitHub didn't list the branches (HTTP {res.status_code}).", 502)
            body = res.json()
            out += [b["name"] for b in body if isinstance(b, dict) and b.get("name")]
            if len(body) < 100:
                break
        q = query.strip().lower()
        return [b for b in out if q in b.lower()] if q else out

    async def commit(self, caller: Caller, ref: RepoRef, branch: str) -> str:
        if not valid_branch(branch):
            raise SourceError("bad_branch", "That isn't a valid branch name.")
        res = await self._get(caller, f"/repos/{quote(ref.owner)}/{quote(ref.name)}/commits/{quote(branch, safe='/')}",
                              headers={"Accept": "application/vnd.github.sha"})
        if res.status_code in (404, 422):
            raise SourceError("branch_not_found", f"{ref.full_name} has no branch called {branch}.", 404)
        if res.status_code != 200:
            raise SourceError("github_error", f"GitHub didn't find the branch's latest commit (HTTP {res.status_code}).", 502)
        sha = res.text.strip()
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise SourceError("github_error", "GitHub answered with something that isn't a commit.", 502)
        return sha

    async def download(self, caller: Caller, ref: RepoRef, sha: str, target: Path, max_bytes: int) -> int:
        """The commit's .tar.gz into `target`. GitHub answers with a short-lived signed link (no token needed there),
        which is streamed to disk and stopped as soon as it passes max_bytes (0 = no limit). Returns the bytes written."""
        res = await self._get(caller, f"/repos/{quote(ref.owner)}/{quote(ref.name)}/tarball/{sha}")
        if res.status_code == 404:
            raise SourceError("repo_not_found", f"Your GitHub connection can't download {ref.full_name}.", 404)
        if res.status_code not in (301, 302, 303, 307, 308) or not res.headers.get("location"):
            raise SourceError("github_error", f"GitHub didn't hand over the code (HTTP {res.status_code}).", 502)
        link = res.headers["location"]
        if not link.startswith("https://"):
            raise SourceError("github_error", "GitHub's download link wasn't https.", 502)
        written = 0
        try:
            async with connector_http.http().stream("GET", link, timeout=httpx.Timeout(120.0, connect=15.0)) as stream:
                if stream.status_code != 200:
                    raise SourceError("github_error", f"Downloading the code failed (HTTP {stream.status_code}).", 502)
                with target.open("wb") as out:
                    async for piece in stream.aiter_bytes(1 << 16):
                        written += len(piece)
                        if max_bytes and written > max_bytes:
                            raise SourceError("repo_too_large", f"The repository is bigger than {max_bytes // (1 << 20)} MB "
                                                                "compressed, the most Kohda reads.", 413)
                        out.write(piece)
        except httpx.HTTPError as e:
            raise SourceError("github_unreachable", f"Downloading the code stopped: {e.__class__.__name__}. Try again.", 502) from e
        log.info("downloaded %s@%s: %d bytes", ref.full_name, sha[:7], written)
        return written
