"""Approve puts a task's database change live, so nobody runs migrations by hand. Only for Kohda's own code: that is
the one database whose migrations Kohda knows how to run (cloud/migrate.py). For other apps the card says what to run.

  before the merge   the branch's migrations that haven't run are tried on the real database and rolled back. One that
                     fails, or that removes something, stops Approve: nothing is merged and nothing has changed.
  after the merge    they run for real, each recorded in cloud.schema_migrations as `kohda-cloud migrate` does.

They run before the new code is deployed, so the Kohda that is running now has to keep working with them: additions only.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from kohda.cloud import migrate
from kohda.coding import github
from kohda.coding.models import Task
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.database.sql import code
from kohda.projects import service as projects
from kohda.projects.models import Project

log = logging.getLogger(__name__)
FOLDER = "src/kohda/cloud/migrations"
FILE = re.compile(rf"{FOLDER}/(\d{{4}}_[\w-]+)\.sql")
ANY_APP = re.compile(r"(^|/)(migrations?|migrate|alembic/versions)/.+\.(sql|py|ts|js|rb|php)$", re.IGNORECASE)
DONE, FAILED = "Kohda's database is updated: ", "The code is merged, but Kohda's database isn't updated: "

# What the running Kohda could miss. Constraints, indexes and defaults may be replaced: no data goes with them.
GONE = re.compile(r"\bdrop\s+(?!constraint\b|index\b|default\b|not\s+null\b)\w+|\btruncate\b|\bdelete\s+from\b|\brename\s+(to|column|constraint)\b"
                  r"|\balter\s+(column\s+)?\S+\s+(set\s+data\s+)?type\b|\bset\s+not\s+null\b|\bdisable\s+row\s+level\b", re.IGNORECASE)
# The same inside a do block, where the statement can be text: fewer words, so that ordinary text isn't taken for one.
GONE_IN_TEXT = re.compile(r"\bdrop\s+(table|schema|column|view|materialized|type|database|sequence|extension)\b|\btruncate\s+|\bdelete\s+from\b"
                          r"|\bdisable\s+row\s+level\b", re.IGNORECASE)
COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
# Ending the transaction would make the trial real.
TRANSACTION = re.compile(r"(?:^|;)\s*(begin|commit|rollback|end|abort|savepoint|release|start\s+transaction|prepare\s+transaction)\b", re.IGNORECASE)

_pool: Any = None


def use(pool: Any) -> None:
    global _pool
    _pool = pool


def _ours(task: Task, project: Project) -> bool:
    s = settings()
    return (projects.is_self(project) and project.repo_full_name.lower() == s.self_repo.lower() and task.base_branch == s.self_branch)


def problem(sql: str) -> str | None:
    """Why this migration can't run by itself, or None."""
    plain = code(sql)
    if TRANSACTION.search(plain):
        return "it starts or ends a transaction itself"
    found = GONE.search(plain) or GONE_IN_TEXT.search(COMMENT.sub(" ", sql))
    return f'it changes or removes something the running Kohda uses ("{" ".join(found[0].split())}")' if found else None


async def waiting(task: Task, project: Project, caller: Caller) -> list[tuple[str, str]]:
    """Approve, before the merge: the branch's migrations that haven't run, [(version, sql)], tried and found to work."""
    if _pool is None or not task.head_sha or not _ours(task, project) or not any(FILE.fullmatch(f["path"]) for f in task.files):
        return []
    async with _pool.connection() as conn:
        done = await migrate.applied(conn)
    for f in task.files:
        known = FILE.fullmatch(f["path"])
        if known and f["status"] != "added" and known[1] in done:
            raise KohdaError(409, "migration_changed", f"This work changes {known[1]}, a database migration that has already run, so the "
                             "change would never reach the database. Ask for changes: it has to add a new migration instead.")
    names = sorted(m[1] for p in await github.folder(caller, project.repo_full_name, FOLDER, task.head_sha) if (m := FILE.fullmatch(p)))
    todo = [(n, await github.file(caller, project.repo_full_name, f"{FOLDER}/{n}.sql", task.head_sha)) for n in names if n not in done]
    for name, sql in todo:
        if why := problem(sql):
            raise KohdaError(409, "migration_refused", f"Nothing was merged. Approve can't run the database migration {name}: {why}. "
                             "Ask for changes so it only adds things.")
    if todo:
        try:
            await _run(todo, real=False)
        except Exception as e:
            log.warning("task %s: its migrations don't work", task.id, exc_info=True)
            raise KohdaError(409, "migration_failed", f"Nothing was merged. The database refused this work's migration: {_said(e)}") from e
    return todo


async def put_live(task: Task, todo: list[tuple[str, str]]) -> str:
    """Approve, after the merge: runs them for real. Returns the line for the task's log; never raises (it is merged)."""
    try:
        await _run(todo, real=True)
    except Exception as e:
        log.exception("task %s: merged, but its migrations didn't run", task.id)
        return f"{FAILED}{_said(e)} Run `uv run kohda-cloud migrate` before you update Kohda."
    return DONE + ", ".join(name for name, _ in todo)


async def _run(todo: list[tuple[str, str]], *, real: bool) -> None:
    async with _pool.connection() as conn, conn.transaction(force_rollback=not real):
        # Never hold up people who are using Kohda: give up instead of waiting behind a long query. "public": as the
        # `migrate` command has it (this pool's own search path starts with Kohda's chat tables).
        await conn.execute("set local lock_timeout = '5s'; set local statement_timeout = '60s'; set local search_path = public")
        for name, sql in todo:
            await migrate.run(conn, name, sql)


def _said(e: Exception) -> str:
    return " ".join(str(e).split("\n")[0].split())[:200].rstrip(".") + "."


def note(task: Task, project: Project) -> str:
    """What the person should know about the database: before Approve, and after it when something is left to do."""
    if task.status == "merged":
        return next((str(n["text"]) for n in reversed(task.log) if str(n["text"]).startswith((DONE, FAILED))), "")
    files = [f["path"] for x in (task.files, *(x.get("files") or [] for x in task.extra)) for f in x if f["status"] != "deleted"]
    if _ours(task, project):
        names = [m[1] for p in files if (m := FILE.fullmatch(p))]
        return f"Approve also updates Kohda's database ({', '.join(names)})." if names else ""
    found = [p for p in files if ANY_APP.search(p)]
    return (f"This changes the app's database ({', '.join(p.rsplit('/', 1)[-1] for p in found[:3])}{'…' if len(found) > 3 else ''}). Approve only "
            "merges the code: unless your deploy runs migrations, run them yourself.") if found else ""
