"""Coding desk rules: a task's life from plan to merge.

  planning ──plan written──▶ plan_ready ──Build it──▶ building ──changes submitted──▶ ready (branch + pull request)
     ▲  └── "Change the plan" ◀┘                         ▲                                │  ├─ Approve ─▶ merged
     └──────────────────────────────────────────────────┴── "Ask for changes" ◀─────────┘  └─ Reject ──▶ rejected
  Approve when newer code clashes with the work ─▶ building (the AI solves the conflict) ─▶ ready, to approve again.
  Cancel (before a pull request) ─▶ cancelled. The AI stopping without a plan or changes ─▶ failed.

There is no background worker: the page polls the task, and each read syncs it with its session (at most every few
seconds per task). GitHub writes happen as the person who started the task (branch, pull request) or who approves or
rejects it (merge, close), through their own GitHub connection. Ending a task deletes its session.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import replace
from datetime import UTC, datetime

from kohda.coding import costs, github, migrations, previews
from kohda.coding.agent import (
    OUTPUTS,
    REPO,
    Agent,
    build_request,
    change_request,
    conflict_request,
    direct_request,
    event_line,
    plan_request,
)
from kohda.coding.models import WORKING, Task
from kohda.coding.plan import MAX_REQUEST, answers_text
from kohda.coding.repository import CodingRepo
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.projects import service as projects
from kohda.projects.models import Project

log = logging.getLogger(__name__)
SYNC_EVERY = 3.0  # seconds between syncs of one task

_repo: CodingRepo | None = None
_agent: Agent | None = None
_locks: dict[str, asyncio.Lock] = {}
_synced: dict[str, float] = {}
# The AI's files reach the Files API a little after it stops: when one is missing, wait this long, then ask the AI once
# to save it again, before the task fails. task id → when it was first missing.
FILE_GRACE = 45.0
_missing: dict[str, float] = {}
SOLVING = "Newer code clashes with this work. Kohda is solving the conflict"
MAX_SOLVES = 3  # times one task's conflicts are solved, before a person has to look
ASKED_AGAIN = "Asked the AI to save its work again"
NO_PREVIEW = "No preview: "


def use(repo: CodingRepo | None, agent: Agent | None = None) -> None:
    global _repo, _agent
    _repo, _agent = repo, agent
    _locks.clear()
    _synced.clear()
    _missing.clear()


def repo() -> CodingRepo:
    if not _repo:
        raise KohdaError(501, "not_available", "The coding desk isn't available on this Kohda.")
    return _repo


def agent() -> Agent:
    if not _agent:
        raise KohdaError(501, "not_available", "The coding desk isn't available on this Kohda.")
    return _agent


def _iso() -> str:
    return datetime.now(UTC).isoformat()


def caller_for(workspace_id: str, user_id: str | None, role: str = "member") -> Caller:
    return Caller(id=f"{workspace_id}:{user_id or ''}", name="", email="", role=role, headers={}, channel="web")


def acting(caller: Caller, project: Project) -> Caller:
    """Who GitHub sees: the person, or Kohda itself for its own code when it has a key for that."""
    return replace(caller, own_github=True) if projects.is_self(project) and settings().self_github_token else caller


async def _context(project: Project) -> str:
    """What onboarding learned, as a starting map for the AI (the code is still the truth)."""
    pr = projects.repo()
    use_id = project.approved_profile_id or project.latest_profile_id
    sp = await pr.profile(project.id, use_id) if pr and use_id else None
    if not sp:
        return ""
    p = sp.effective()
    body = {
        "summary": p.summary, "domain": p.domain.label,
        "features": [f.title + (f": {f.summary}" if f.summary else "") for f in p.features][:40],
        "stack": {"languages": [lang["name"] for lang in p.stack.languages[:6]], "frameworks": p.stack.frameworks},
        "pages": [{"route": pg.route, "file": pg.file} for pg in p.pages[:80]],
        "endpoints": [{"route": e.key, "file": e.file} for e in p.endpoints[:150]],
        "dataModels": [{"name": e.name, "file": e.file} for e in p.entities[:80]],
    }
    return (_repos_note(project) + "## The project, from Kohda's onboarding (a map to start from; read the real files)\n"
            f"<project_profile>\n{json.dumps(body, ensure_ascii=False)}\n</project_profile>")


def _others(project: Project) -> list[dict]:
    """The project's other repos as the AI's machine has them: [{repo, baseBranch, mount, folder}]."""
    from kohda.coding.agent import mount_for
    from kohda.projects.runner import folder_for

    return [{"repo": full, "baseBranch": branch, "folder": folder_for(full, project.repos),
             "mount": mount_for(folder_for(full, project.repos))} for full, branch in project.repos[1:]]


def _repos_note(project: Project) -> str:
    others = _others(project)
    if not others:
        return ""
    main = project.repos[0][0]
    from kohda.projects.runner import folder_for

    lines = [f"- {REPO}: {main} (the main one). In the profile its files start with {folder_for(main, project.repos)}/."]
    lines += [f"- {x['mount']}: {x['repo']}. In the profile its files start with {x['folder']}/." for x in others]
    return ("## This app is in more than one repository\n" + "\n".join(lines) +
            "\nChange whichever ones the request needs (for example the pages in the frontend and the routes in the "
            "backend). submit.py hands over the changes of all of them; each gets its own pull request.\n\n")


def _request(task: Task, context: str) -> str:
    from kohda.database import (
        auto,  # Kohda's own files, for the task that connects the app's data
    )

    return "\n\n".join(x for x in (f"# {task.title}", auto.expand(task.details), context) if x)


def _plan_file() -> str:
    return f"plan-{int(time.time() * 1000)}.md"


# ---------------------------------------------------------------- actions


async def create(workspace_id: str, project: Project, caller: Caller, user_id: str, title: str, details: str,
                 base_branch: str | None = None, *, plan: bool = True, ends_project: bool = False) -> Task:
    """`base_branch`: where the work starts and Approve merges (the project's branch unless the person chose one).
    `plan=False`: build at once, for a task that leaves nothing to decide. `ends_project`: merging it deletes the project."""
    if not project.repo_full_name:
        raise KohdaError(409, "no_repo", f"{project.name} has no repository in Kohda, so there is no code to change here.")
    caller = acting(caller, project)
    token = await github.token(caller)
    base_branch = base_branch or project.branch
    if projects.is_self(project) and not await github.can_push(caller, project.repo_full_name):  # nobody checked it before
        if caller.own_github:
            raise KohdaError(409, "no_access", f"Kohda's own GitHub key (KOHDA_SELF_GITHUB_TOKEN) can't write to {project.repo_full_name}. "
                             "Whoever runs this Kohda has to replace it. Connecting your own GitHub doesn't change this.")
        raise KohdaError(409, "no_access", f"Your connected GitHub account can't write to {project.repo_full_name}. Connect one that "
                         "can in Settings › Connections, or ask the repository's owner to give this one write access. Or, so nobody needs their own: put a GitHub "
                         "token that can write there in KOHDA_SELF_GITHUB_TOKEN.")
    if base_branch != project.branch and not await github.branch_head(caller, project.repo_full_name, base_branch):
        raise KohdaError(400, "unknown_branch", f"{project.repo_full_name} has no branch named {base_branch}.")
    task = await repo().add(workspace_id, project.id, user_id, title, details, base_branch)
    task.plan_file, task.ends_project = _plan_file(), ends_project
    if not plan:
        task.status = "building"
    others = _others(project)
    task.extra = [{"repo": x["repo"], "baseBranch": x["baseBranch"]} for x in others]
    try:
        request = _request(task, await _context(project))
        began = _iso()
        task.session_id = await agent().start(
            title=f"Kohda #{task.number}: {title}", repo=project.repo_full_name, token=token, branch=base_branch,
            base=base_branch, text=plan_request(request, task.plan_file, again=False) if plan else direct_request(request),
            metadata={"kohda_task": task.id, "kohda_project": project.id},
            **({"extra": [{"repo": x["repo"], "baseBranch": x["baseBranch"], "mount": x["mount"]} for x in others]}
               if others else {}))
        costs.start(task, "plan" if plan else "build", began)
    except KohdaError as e:
        task.status, task.error = "failed", e.message
    except Exception:
        log.exception("coding task %s didn't start", task.id)
        task.status, task.error = "failed", "The AI couldn't start. Try again in a minute."
    task.note(_iso(), f"Problem: {task.error}" if task.error else "Reading the code to write a plan" if plan else "Building it")
    if task.error:
        costs.finish(task, _iso())
    await repo().save(task)
    return task


async def replan(task: Task, project: Project, change: str = "", answers: list[tuple[str, str]] | None = None) -> Task:
    """A new plan, from the request as it was plus what the person wants different, or their answers to its questions."""
    _need(task, "plan_ready", "The plan can only be changed once it's written.")
    said = [answers_text(answers)] if answers else []
    said += [f"Change to the plan: {change.strip()}"] if change.strip() else []
    if not said:
        raise KohdaError(400, "bad_request", "Say what should change in the plan.")
    details = "\n\n".join(x for x in (task.details, *said) if x)
    if len(details) > MAX_REQUEST:
        raise KohdaError(400, "too_long", "This request has become too long. Cancel the task and start a new one.")
    task.details, task.plan_file, task.plan = details, _plan_file(), None
    await agent().message(task.session_id or "", plan_request(_request(task, ""), task.plan_file, again=True))
    task.status = "planning"
    costs.start(task, "replan", _iso())
    task.note(_iso(), "Writing a new plan" + (" with the answers" if answers else ""))
    await repo().save(task)
    return task


async def build(task: Task, project: Project) -> Task:
    _need(task, "plan_ready", "Build starts once the plan is ready.")
    await agent().build(task.session_id or "", build_request(_request(task, ""), task.plan))
    task.status = "building"
    costs.start(task, "build", _iso())
    task.note(_iso(), "Building it")
    await repo().save(task)
    return task


async def ask_changes(task: Task, text: str) -> Task:
    _need(task, "ready", "Changes can be asked for once the work is ready.")
    await agent().build(task.session_id or "", change_request(text))
    task.status = "building"
    costs.start(task, "changes", _iso())
    task.note(_iso(), f"Asked for a change: {text[:200]}")
    await repo().save(task)
    await previews.end(task.id)  # it shows the work from before
    return task


async def approve(task: Task, project: Project, caller: Caller) -> Task:
    _need(task, "ready", "Only finished work can be approved.")
    caller = acting(caller, project)
    pulls = [x for x in task.extra if x.get("prNumber")]
    if not (task.pr_number and task.head_sha) and not pulls:
        raise KohdaError(409, "no_pull_request", "There's no pull request to merge.")
    database = await migrations.waiting(task, project, caller)  # before anything is merged: it may say no
    # The other repos first (usually the backend: the frontend's change may need it), then the main one. A repo
    # already merged by an earlier try is skipped, so Approve can be pressed again after a problem.
    for x in pulls:
        if x.get("mergedSha"):
            continue
        try:
            x["mergedSha"] = await github.merge(caller, x["repo"], x["prNumber"], x["headSha"], f"{task.title} (#{x['prNumber']})")
        except KohdaError:
            await repo().save(task)
            if await _solve_conflicts(task, project, caller):
                return task
            raise
        task.note(_iso(), f"Merged into {x['repo']} ({x['baseBranch']})")
        await repo().save(task)
    if task.pr_number and task.head_sha:
        try:
            task.merged_sha = await github.merge(caller, project.repo_full_name, task.pr_number, task.head_sha,
                                                 f"{task.title} (#{task.pr_number})")
        except KohdaError:
            if await _solve_conflicts(task, project, caller):
                return task
            raise
        task.note(_iso(), f"Merged into {task.base_branch}")
    task.status = "merged"
    if database:
        await repo().save(task)  # merged, whatever happens next
        task.note(_iso(), await migrations.put_live(task, database))
    from kohda.panel import (
        service as panels,  # "Add the chatbot": merging its task switches the panel on
    )

    try:
        if await panels.installed(task, caller, project.repo_full_name):
            task.note(_iso(), "The chat panel is switched on: it shows in the app once this change is live")
    except Exception:  # never fails the merge
        log.warning("couldn't switch the panel on after task %s", task.id, exc_info=True)
    try:
        from kohda.visitors import service as visitors

        if await visitors.installed(task, caller):
            task.note(_iso(), "The public website's chat is switched on: it shows there once this change is live")
    except Exception:
        log.warning("couldn't switch the visitor chat on after task %s", task.id, exc_info=True)
    try:
        from kohda.database import auto

        if await auto.installed(task):
            task.note(_iso(), "Kohda connects to the app's data by itself once this change is live")
    except Exception:
        log.warning("couldn't start connecting the data after task %s", task.id, exc_info=True)
    await _finish(task)
    if task.ends_project:  # last: the task goes with its project
        from kohda.projects import removal

        try:
            if await removal.finish(task):
                task.note(_iso(), "The project was deleted from Kohda")
        except Exception:  # never fails the merge: Delete project still works
            log.exception("couldn't delete the project after task %s", task.id)
            task.note(_iso(), "Kohda couldn't delete the project. Delete it on its page.")
            await repo().save(task)
    return task


async def _solve_conflicts(task: Task, project: Project, caller: Caller) -> bool:
    """A merge GitHub refused. When it's a conflict, the AI brings the newest code into its work and solves it; the person
    then sees the result and approves again. False when something else is wrong."""
    mounts = {x["repo"]: x["mount"] for x in _others(project)}
    waiting = [{"repo": x["repo"], "baseBranch": x["baseBranch"], "mount": mounts[x["repo"]], "number": x["prNumber"]}
               for x in task.extra if x.get("prNumber") and not x.get("mergedSha") and x["repo"] in mounts]
    if task.pr_number:
        waiting.append({"repo": project.repo_full_name, "baseBranch": task.base_branch, "mount": REPO, "number": task.pr_number})
    clash = [x for x in waiting if await github.conflicts(caller, x["repo"], x["number"])]
    if not clash:
        return False
    if sum(n.get("text") == SOLVING for n in task.log) >= MAX_SOLVES:
        raise KohdaError(409, "still_conflicts", f"Kohda solved this task's conflicts {MAX_SOLVES} times and newer code clashes "
                         "again. Reject it and start the task again: it then starts from the newest code.")
    try:
        await agent().build(task.session_id or "", conflict_request(clash, [x["repo"] for x in task.extra if x.get("mergedSha")]))
    except KohdaError:
        raise
    except Exception as e:
        log.exception("coding task %s: couldn't ask the AI to solve the conflict", task.id)
        raise KohdaError(409, "still_conflicts", "Newer code clashes with this work, and the AI's session can't be reached to "
                         "solve it. Try again, or reject it and start the task again.") from e
    task.status = "building"
    costs.start(task, "conflicts", _iso())
    task.note(_iso(), SOLVING)
    await repo().save(task)
    await previews.end(task.id)
    return True


async def reject(task: Task, project: Project, caller: Caller) -> Task:
    _need(task, "ready", "Only finished work can be rejected; cancel it instead.")
    caller = acting(caller, project)
    if task.pr_number:
        await github.close(caller, project.repo_full_name, task.pr_number, task.branch)
    for x in task.extra:
        if x.get("prNumber"):
            await github.close(caller, x["repo"], x["prNumber"], task.branch)
    task.status = "rejected"
    task.note(_iso(), "Rejected: the pull request was closed and the branch deleted")
    await _finish(task)
    return task


async def cancel(task: Task) -> Task:
    _need(task, ("planning", "plan_ready", "building"), "This task has already finished.")
    task.status = "cancelled"
    task.note(_iso(), "Cancelled")
    await _finish(task)
    return task


def _need(task: Task, status: str | tuple[str, ...], message: str) -> None:
    if task.status not in ((status,) if isinstance(status, str) else status):
        raise KohdaError(409, "wrong_state", message)


async def _finish(task: Task) -> None:
    """The task is over: save, then delete its preview and its session (the clone and the token in it)."""
    costs.finish(task, _iso())
    await repo().save(task)
    try:
        await previews.end(task.id)
    except Exception:  # its link says no by itself once the task isn't waiting for a yes
        log.warning("couldn't delete the preview of task %s", task.id, exc_info=True)
    if task.session_id:
        try:
            await agent().end(task.session_id)
        except Exception:  # the session expires on its own; never fail the person's action for this
            log.warning("couldn't end coding session %s", task.session_id, exc_info=True)


async def extras(task: Task, project: Project) -> dict:
    """For a task under review: the repository's CI checks (read live from GitHub as the task's starter; a problem there
    never hides the task) and whether Kohda has a preview of it: {state: ready, pages} or {state: none, note}. And what
    Approve does, or did, to the database."""
    database = migrations.note(task, project) if task.status in ("ready", "merged") else ""
    about = {"database": database} if database else {}
    # the main repo's, else the first other repo with a pull request (a backend-only change)
    where = (project.repo_full_name, task.head_sha) if task.head_sha else next(
        ((x["repo"], x["headSha"]) for x in task.extra if x.get("headSha")), (None, None))
    if task.status != "ready" or not where[1]:
        return about
    who = acting(caller_for(task.workspace_id, task.created_by), project)
    try:
        checks = await github.checks(who, where[0], where[1])
    except KohdaError:
        checks = {"state": "unknown"}
    drawn = await previews.pages(task.id)
    why = next((str(n["text"]).removeprefix(NO_PREVIEW) for n in reversed(task.log) if str(n["text"]).startswith(NO_PREVIEW)), "")
    return {**about, "checks": checks, "preview": {"state": "ready", "pages": len(drawn)} if drawn else {"state": "none", "note": why}}


async def find(caller: Caller, project_id: str) -> Project:
    workspace_id = caller.id.partition(":")[0]
    pr = projects.repo()
    project = await pr.project(workspace_id, project_id) if pr else None
    if not project:
        raise KohdaError(404, "not_found", "No such project.")
    return project


async def by_number(project_id: str, number: int) -> Task:
    for t in await repo().list(project_id):
        if t.number == number:
            return t
    raise KohdaError(404, "not_found", f"There's no task #{number} in this project.")


# ---------------------------------------------------------------- syncing with the session


async def sync(task: Task, project: Project, *, force: bool = False) -> Task:
    if task.status not in WORKING or not task.session_id:
        return task
    if not force and time.monotonic() - _synced.get(task.id, 0) < SYNC_EVERY:
        return task
    lock = _locks.setdefault(task.id, asyncio.Lock())
    async with lock:
        fresh = await repo().get(task.project_id, task.id)
        if not fresh or fresh.status not in WORKING:
            return fresh or task
        task = fresh
        try:
            await _sync(task, project)
        except KohdaError as e:
            if e.code == github.UNREACHABLE:  # the network: keep the AI's work and try again on the next sync
                task.note(_iso(), "GitHub didn't answer. Trying again…")
                await repo().save(task)
            else:
                task.status, task.error = "failed", e.message
                task.note(_iso(), f"Problem: {e.message}")
                await _finish(task)
        except Exception:
            log.exception("coding task %s didn't sync", task.id)
        finally:
            _synced[task.id] = time.monotonic()
        return task


async def _missing_file(task: Task, ask: str) -> bool:
    """The AI stopped but its file isn't there (yet). True while the task should keep waiting: first for the file to
    arrive, then for the AI to save it again (asked once, noted in the log so every Kohda server knows)."""
    first = _missing.setdefault(task.id, time.monotonic())
    if time.monotonic() - first < FILE_GRACE:
        return True
    _missing.pop(task.id, None)
    if any(n.get("text") == ASKED_AGAIN for n in task.log[-5:]):
        return False
    await agent().message(task.session_id or "", ask)
    task.note(_iso(), ASKED_AGAIN)
    return True


async def _sync(task: Task, project: Project) -> None:
    state = await agent().read(task.session_id or "", task.events_since)
    for e in state.events:
        line = event_line(e)
        if line:
            task.note(e.get("processed_at") or _iso(), line)
        task.events_since = e.get("processed_at") or e.get("created_at") or task.events_since
    task.cost_usd = max(task.cost_usd, state.cost_usd)
    costs.update(task, state.usage, state.cost_usd)
    if state.status == "terminated":
        task.status, task.error = "failed", "The AI's session ended unexpectedly. Start a new task."
        await _finish(task)
        return
    # A stopped session is checked on every sync, not only when its idle event arrives: the AI's file can land later,
    # and a restart must not leave the task waiting forever. Right after "Build it" the session can still look idle from
    # before; that only starts the wait in _missing_file, never fails the task.
    idle = [e for e in state.events if e.get("type") == "session.status_idle"]
    if state.status != "idle":
        await repo().save(task)
        return
    stop = (idle[-1].get("stop_reason") or {}).get("type") if idle else None
    stopped_at = (idle[-1].get("processed_at") if idle else None) or _iso()  # the step's end, not when it was noticed
    if task.status == "planning":
        plan = await agent().output(task.session_id or "", task.plan_file or "")
        if plan:
            _missing.pop(task.id, None)
            task.plan, task.status = plan, "plan_ready"
            costs.end(task, stopped_at)
            task.note(_iso(), "The plan is ready")
        elif not await _missing_file(task, f"Your plan isn't at {OUTPUTS}/{task.plan_file}. Write it there now with "
                                     "your file tool (the same plan, in the labels asked for), then stop."):
            task.status, task.error = "failed", "The AI stopped without writing a plan."
            await _finish(task)
            return
        await repo().save(task)
        return
    got = await agent().newest_changes(task.session_id or "", task.output_id)
    if not got:
        if stop == "requires_action":
            await repo().save(task)
            return
        if await _missing_file(task, "Your finished work wasn't handed over. Run python3 /submit.py with your summary "
                               "now (as asked before), then stop."):
            await repo().save(task)
            return
        task.status, task.error = "failed", "The AI finished without handing over any changes."
        await _finish(task)
        return
    _missing.pop(task.id, None)
    output_id, changes = got
    creator = acting(caller_for(task.workspace_id, task.created_by), project)
    message = f"{task.title}\n\nKohda coding desk, task #{task.number}"
    task.summary = str(changes.get("summary") or "")[:20_000]
    body = f"{task.summary}\n\n---\nMade by Kohda's coding desk (task #{task.number}). Approve it in Kohda to merge."
    files = changes.get("files") or []
    if files:
        task.head_sha = await github.commit_changes(creator, project.repo_full_name, task.branch, changes["base"], message, files)
        task.pr_number, task.pr_url = await github.open_pull(creator, project.repo_full_name, task.branch,
                                                             task.base_branch, task.title, body)
    task.files = [{"path": f["path"], "status": f["status"]} for f in files]
    known = {x["repo"].lower(): x for x in task.extra}
    for other in changes.get("repos") or []:  # only repos of this project, never one the session names itself
        x = known.get(str(other.get("repo") or "").lower())
        if not x or not other.get("files") or x.get("mergedSha"):  # merged by an Approve that stopped at another repo
            continue
        x["headSha"] = await github.commit_changes(creator, x["repo"], task.branch, other["base"], message, other["files"])
        x["prNumber"], x["prUrl"] = await github.open_pull(creator, x["repo"], task.branch, x["baseBranch"], task.title, body)
        x["files"] = [{"path": f["path"], "status": f["status"]} for f in other["files"]]
    if none := await previews.keep(task.id, changes.get("preview")):
        task.note(_iso(), NO_PREVIEW + none)
    task.output_id, task.status = output_id, "ready"
    costs.end(task, stopped_at)
    pulls = ([f"#{task.pr_number}"] if task.pr_number else []) + [f"{x['repo']} #{x['prNumber']}" for x in task.extra if x.get("prNumber")]
    task.note(_iso(), f"Ready to review: pull request{'s' if len(pulls) > 1 else ''} {', '.join(pulls)}")
    await repo().save(task)
