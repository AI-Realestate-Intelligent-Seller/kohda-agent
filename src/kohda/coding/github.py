"""GitHub writes for the coding desk, made as the person through their own GitHub connection (Kohda's own code: with
KOHDA_SELF_GITHUB_TOKEN when it's set): one commit on the
task's branch (Git data API), the pull request, its checks, the merge on Approve, and tidying up on Reject."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

import httpx

from kohda.cloud import connections
from kohda.connectors.http import ToolError, call, http
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError

API = "https://api.github.com"
JSON = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
UNREACHABLE = "github_unreachable"  # the network, not GitHub's answer: the desk tries again instead of failing the task
RETRY_WAIT = (1.0, 3.0, 6.0)  # seconds between tries of one call
CONFLICT_WAIT = (1.0, 2.0, 3.0)  # seconds between looks while GitHub works out whether a pull request can merge
# Calls that are harmless to repeat even when the first try may have reached GitHub (a read or write timeout):
# reads, and the Git objects, which GitHub keeps by their content.
_REPEATABLE = ("/git/blobs", "/git/trees", "/git/commits")


def _never_sent(e: BaseException) -> bool:
    return isinstance(e, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout)


def _own(caller: Caller, repo: str) -> bool:
    return bool(caller and caller.own_github) and repo.lower() == settings().self_repo.lower()


async def _call(caller: Caller, method: str, repo: str, path: str, **kw: Any) -> httpx.Response:
    url = f"{API}/repos/{repo}{path}"
    if not _own(caller, repo):
        return await call(caller, "github", method, url, headers=dict(JSON), **kw)
    try:
        res = await http().request(method, url, headers={**JSON, "Authorization": f"Bearer {settings().self_github_token}"}, **kw)
    except httpx.HTTPError as e:
        raise ToolError(f"Couldn't reach GitHub: {e.__class__.__name__}.") from e
    if res.status_code == 401:
        raise ToolError("GitHub doesn't accept Kohda's own key (KOHDA_SELF_GITHUB_TOKEN): it may have expired. Put a new one in Kohda's "
                        "settings file and restart.")
    return res


async def token(caller: Caller) -> str:
    if caller.own_github:
        return settings().self_github_token
    try:
        return await connections.access_token(caller, "github")
    except KohdaError as e:
        raise KohdaError(409, "github_not_connected", "Connect GitHub in Settings › Connections first: the coding desk "
                         "works with your own GitHub account.") from e


async def can_push(caller: Caller, repo: str) -> bool:
    """This person's GitHub can see the repository and write to it."""
    info = await _gh(caller, "GET", repo, "", missing_ok=True)
    return bool(((info or {}).get("permissions") or {}).get("push"))


async def works(caller: Caller) -> bool:
    """GitHub still accepts this person's connection. (No answer, or a rate limit, isn't the connection's fault.)"""
    try:
        await call(caller, "github", "GET", f"{API}/user")
    except ToolError as e:
        return isinstance(e.__cause__, httpx.HTTPError) or "too many requests" in str(e)
    return True


async def _gh(caller: Caller, method: str, repo: str, path: str, body: Any = None, *, missing_ok: bool = False) -> Any:
    repeatable = method == "GET" or (method == "POST" and path in _REPEATABLE)
    for wait in (*RETRY_WAIT, None):
        try:
            res = await _call(caller, method, repo, path, **({"json": body} if body is not None else {}))
            break
        except ToolError as e:
            cause = e.__cause__
            if not isinstance(cause, httpx.HTTPError):  # not the network: the connection itself
                raise KohdaError(409, "no_access" if _own(caller, repo) else "github_not_connected", str(e).replace(" (Offer connect_account.)", "")) from e
            if wait is None or not (_never_sent(cause) or repeatable):
                raise KohdaError(503, UNREACHABLE, f"GitHub didn't answer ({type(cause).__name__}). Kohda tries again "
                                 "by itself.") from e
            await asyncio.sleep(wait)
    if res.status_code == 204:
        return None
    if missing_ok and res.status_code in (404, 422):
        return None
    if res.status_code >= 400:
        message = str((res.json() if res.content else {}).get("message") or res.status_code)[:200]
        if _own(caller, repo) and res.status_code in (403, 404):
            message = (f"Kohda's own GitHub key (KOHDA_SELF_GITHUB_TOKEN) may not do this on {repo}. It needs Contents and Pull requests: "
                       f"read and write. ({message})")
        elif res.status_code == 403:
            message = f"Your GitHub account may not do this on {repo}. Check that you can push to it. ({message})"
        elif res.status_code == 404:
            message = f"GitHub couldn't find this on {repo}, or your account can't see it."
        elif res.status_code == 409 or "merge" in path:
            message = f"GitHub refused: {message}"
        raise KohdaError(502, "github_error", message)
    return res.json() if res.content else None


async def branch_head(caller: Caller, repo: str, branch: str) -> str | None:
    found = await _gh(caller, "GET", repo, f"/git/ref/heads/{quote(branch)}", missing_ok=True)
    return found["object"]["sha"] if found else None


async def commit_changes(caller: Caller, repo: str, branch: str, base: str, message: str, files: list[dict]) -> str:
    """Puts the submitted files on `branch` as one commit on top of `base` (or of the branch, if it has work already).
    Returns the new head."""
    head = await branch_head(caller, repo, branch)
    # A submission holds the task's whole change against `base`, so the tree starts from base's; a resubmission
    # goes on top of the branch's last commit, so the pull request shows each round.
    base_tree = (await _gh(caller, "GET", repo, f"/git/commits/{base}"))["tree"]["sha"]
    entries = []
    for f in files:
        if f["status"] == "deleted":
            entries.append({"path": f["path"], "mode": "100644", "type": "blob", "sha": None})
            continue
        blob = await _gh(caller, "POST", repo, "/git/blobs", {"content": f.get("content") or "", "encoding": "base64"})
        entries.append({"path": f["path"], "mode": f.get("mode") or "100644", "type": "blob", "sha": blob["sha"]})
    tree = (await _gh(caller, "POST", repo, "/git/trees", {"base_tree": base_tree, "tree": entries}))["sha"]
    if head and (await _gh(caller, "GET", repo, f"/git/commits/{head}"))["tree"]["sha"] == tree:
        return head  # already there: an earlier try got this far before the network dropped
    parents = [head or base]
    if head and head != base:  # the work was brought onto newer code: say so, or GitHub still sees the old conflict
        since = await _gh(caller, "GET", repo, f"/compare/{base}...{head}", missing_ok=True)
        if since and since.get("status") not in ("ahead", "identical"):
            parents.append(base)
    sha = (await _gh(caller, "POST", repo, "/git/commits", {"message": message, "tree": tree, "parents": parents}))["sha"]
    if head:
        await _gh(caller, "PATCH", repo, f"/git/refs/heads/{quote(branch)}", {"sha": sha, "force": False})
    else:
        made = await _gh(caller, "POST", repo, "/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha}, missing_ok=True)
        if made is None:  # 422: an earlier try made the branch
            await _gh(caller, "PATCH", repo, f"/git/refs/heads/{quote(branch)}", {"sha": sha, "force": False})
    return sha


async def open_pull(caller: Caller, repo: str, branch: str, base: str, title: str, body: str) -> tuple[int, str]:
    owner = repo.split("/")[0]
    found = await _gh(caller, "GET", repo, f"/pulls?state=open&head={quote(owner)}:{quote(branch)}")
    pull = found[0] if found else await _gh(caller, "POST", repo, "/pulls",
                                            {"title": title, "body": body, "head": branch, "base": base}, missing_ok=True)
    if pull is None:  # 422: an earlier try opened it
        again = await _gh(caller, "GET", repo, f"/pulls?state=open&head={quote(owner)}:{quote(branch)}")
        if not again:
            raise KohdaError(502, "github_error", "GitHub wouldn't open the pull request. Try again.")
        pull = again[0]
    return pull["number"], pull["html_url"]


async def checks(caller: Caller, repo: str, sha: str) -> dict:
    """The repository's CI on this commit: none, waiting, passed or failed."""
    runs = (await _gh(caller, "GET", repo, f"/actions/runs?head_sha={sha}&per_page=20", missing_ok=True) or {}).get("workflow_runs") or []
    if not runs:
        return {"state": "none"}
    latest = {r["workflow_id"]: r for r in sorted(runs, key=lambda r: r["run_number"])}.values()
    bad = next((r for r in latest if r["status"] == "completed" and r["conclusion"] not in ("success", "skipped", "neutral")), None)
    if bad:
        return {"state": "failed", "note": f'"{bad["name"]}" ended as {bad["conclusion"]}', "url": bad["html_url"]}
    if any(r["status"] != "completed" for r in latest):
        return {"state": "waiting"}
    return {"state": "passed"}


async def merge(caller: Caller, repo: str, number: int, sha: str, title: str) -> str:
    """Merges exactly the commit that was reviewed; GitHub refuses if the branch moved since."""
    done = await _gh(caller, "PUT", repo, f"/pulls/{number}/merge", {"sha": sha, "merge_method": "squash", "commit_title": title})
    return done["sha"]


async def conflicts(caller: Caller, repo: str, number: int) -> bool:
    """The pull request can't merge because newer code changed the same lines. GitHub works this out in the background."""
    for wait in (*CONFLICT_WAIT, None):
        pull = await _gh(caller, "GET", repo, f"/pulls/{number}")
        if pull.get("mergeable") is not None or wait is None:
            return pull.get("state") == "open" and pull.get("mergeable") is False
        await asyncio.sleep(wait)
    return False


async def close(caller: Caller, repo: str, number: int | None, branch: str) -> None:
    if number:
        await _gh(caller, "PATCH", repo, f"/pulls/{number}", {"state": "closed"}, missing_ok=True)
    await _gh(caller, "DELETE", repo, f"/git/refs/heads/{quote(branch)}", missing_ok=True)


HOSTS = ("vercel", "netlify", "render", "cloudflare", "pages", "preview", "deploy", "amplify", "railway", "fly")


async def app_addresses(caller: Caller, repo: str) -> list[str]:
    """Where the app is online, from GitHub: the repo's website field and its production deploys' addresses."""
    found: list[str] = []
    info = await _gh(caller, "GET", repo, "", missing_ok=True) or {}
    if info.get("homepage"):
        found.append(info["homepage"])
    deployments = await _gh(caller, "GET", repo, "/deployments?per_page=30", missing_ok=True) or []
    for d in deployments:
        env = (d.get("environment") or "").lower()
        if not (d.get("production_environment") or env.startswith("prod")):
            continue
        statuses = await _gh(caller, "GET", repo, f"/deployments/{d['id']}/statuses?per_page=3", missing_ok=True) or []
        url = next((s.get("environment_url") for s in statuses if s.get("state") == "success" and s.get("environment_url")), "")
        if url:
            found.append(url)
        if len(found) >= 4:
            break
    return found


async def preview(caller: Caller, repo: str, sha: str) -> dict:
    """The branch's preview deploy, from what the host reported back to GitHub (Vercel, Netlify, Render, Cloudflare
    Pages… all do): GitHub deployments first, then commit statuses. No host key needed.
    {state: ready | building | failed | none, url?, host?}"""
    deployments = await _gh(caller, "GET", repo, f"/deployments?sha={sha}&per_page=10", missing_ok=True) or []
    building = False
    for d in deployments:  # newest first
        statuses = await _gh(caller, "GET", repo, f"/deployments/{d['id']}/statuses?per_page=5", missing_ok=True) or []
        if not statuses:
            building = True
            continue
        s = statuses[0]
        url = s.get("environment_url") or s.get("target_url") or ""
        host = (d.get("environment") or s.get("creator", {}).get("login") or "").strip()
        if s["state"] == "success" and url:
            return {"state": "ready", "url": url, "host": host}
        if s["state"] in ("pending", "queued", "in_progress"):
            building = True
        elif s["state"] in ("failure", "error") and not building:
            return {"state": "failed", "url": s.get("target_url") or "", "host": host}
    combined = await _gh(caller, "GET", repo, f"/commits/{sha}/status", missing_ok=True) or {}
    for s in combined.get("statuses") or []:
        context = (s.get("context") or "").lower()
        if not any(h in context for h in HOSTS) or not s.get("target_url"):
            continue
        if s["state"] == "success":
            return {"state": "ready", "url": s["target_url"], "host": s.get("context")}
        if s["state"] == "pending":
            building = True
    return {"state": "building"} if building else {"state": "none"}
