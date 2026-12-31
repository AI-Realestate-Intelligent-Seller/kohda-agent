"""Where coding tasks are kept: Postgres (cloud.coding_tasks) or memory (tests, no database)."""

from __future__ import annotations

from dataclasses import fields, replace
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.cloud.models import new_id, now
from kohda.coding.models import Task

COLUMNS = ", ".join(f.name for f in fields(Task))
SAVED = ("status", "session_id", "plan_file", "plan", "summary", "files", "log", "events_since", "output_id", "head_sha",
         "pr_number", "pr_url", "merged_sha", "cost_usd", "error", "extra", "ends_project")
JSON = ("files", "log", "extra")


class CodingRepo(Protocol):
    async def add(self, workspace_id: str, project_id: str, user_id: str, title: str, details: str,
                  base_branch: str) -> Task: ...
    async def get(self, project_id: str, task_id: str) -> Task | None: ...
    async def by_id(self, task_id: str) -> Task | None: ...
    async def list(self, project_id: str) -> list[Task]: ...
    async def save(self, task: Task) -> None: ...


def _task(row: dict) -> Task:
    return Task(**{**row, "cost_usd": float(row["cost_usd"] or 0)})


class PostgresCodingRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def add(self, workspace_id: str, project_id: str, user_id: str, title: str, details: str,
                  base_branch: str) -> Task:
        tid = new_id("cod")
        rows = await self._all(
            "insert into cloud.coding_tasks (id, workspace_id, project_id, number, created_by, title, details, status,"
            " base_branch, branch) select %s, %s, %s, coalesce(max(number), 0) + 1, %s, %s, %s, 'planning', %s,"
            " 'kohda/task-' || (coalesce(max(number), 0) + 1) || %s from cloud.coding_tasks where project_id = %s"
            f" returning {COLUMNS}", tid, workspace_id, project_id, user_id, title, details, base_branch, f"-{tid[-6:]}", project_id)
        return _task(rows[0])

    async def get(self, project_id: str, task_id: str) -> Task | None:
        rows = await self._all(f"select {COLUMNS} from cloud.coding_tasks where project_id = %s and id = %s",
                               project_id, task_id)
        return _task(rows[0]) if rows else None

    async def by_id(self, task_id: str) -> Task | None:
        rows = await self._all(f"select {COLUMNS} from cloud.coding_tasks where id = %s", task_id)
        return _task(rows[0]) if rows else None

    async def list(self, project_id: str) -> list[Task]:
        rows = await self._all(f"select {COLUMNS} from cloud.coding_tasks where project_id = %s"
                               " order by created_at desc limit 100", project_id)
        return [_task(r) for r in rows]

    async def save(self, task: Task) -> None:
        values = [Jsonb(getattr(task, k)) if k in JSON else getattr(task, k) for k in SAVED]
        sets = ", ".join(f"{k} = %s" for k in SAVED)
        rows = await self._all(f"update cloud.coding_tasks set {sets}, updated_at = now() where id = %s"
                               " returning updated_at", *values, task.id)
        if rows:
            task.updated_at = rows[0]["updated_at"]


class MemoryCodingRepo:
    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}

    async def add(self, workspace_id: str, project_id: str, user_id: str, title: str, details: str,
                  base_branch: str) -> Task:
        number = 1 + max((t.number for t in self.tasks.values() if t.project_id == project_id), default=0)
        tid = new_id("cod")
        t = Task(id=tid, workspace_id=workspace_id, project_id=project_id, number=number, created_by=user_id,
                 title=title, details=details, status="planning", base_branch=base_branch,
                 branch=f"kohda/task-{number}-{tid[-6:]}", created_at=now(), updated_at=now())
        self.tasks[t.id] = t
        return replace(t)

    async def get(self, project_id: str, task_id: str) -> Task | None:
        t = self.tasks.get(task_id)
        return replace(t, files=list(t.files), log=list(t.log), extra=[dict(x) for x in t.extra]) if t and t.project_id == project_id else None

    async def by_id(self, task_id: str) -> Task | None:
        t = self.tasks.get(task_id)
        return await self.get(t.project_id, task_id) if t else None

    async def list(self, project_id: str) -> list[Task]:
        found = [t for t in self.tasks.values() if t.project_id == project_id]
        return sorted(found, key=lambda t: t.created_at, reverse=True)

    async def save(self, task: Task) -> None:
        task.updated_at = now()
        self.tasks[task.id] = replace(task, files=list(task.files), log=list(task.log), extra=[dict(x) for x in task.extra])
