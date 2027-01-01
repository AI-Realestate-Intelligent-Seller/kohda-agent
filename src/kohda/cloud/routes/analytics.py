"""Analytics: what the coding desk's tasks cost and how long they took, across the workspace's projects. For the
workspace's owners and admins only (the people who manage projects); Kohda's own project only for its developers.

  GET /workspaces/{id}/analytics/coding?project=&since=&until=&sort=&order=&page=&size=
      {stats, projects, tasks, total, page, size}: the totals and one page of the tasks, filtered and sorted"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from kohda.api.tracing import TracedRoute
from kohda.cloud.security import Me, Repo, member_of
from kohda.coding import costs
from kohda.coding import service as desk
from kohda.core.errors import KohdaError
from kohda.projects import service as projects

router = APIRouter(prefix="/workspaces/{workspace_id}/analytics", tags=["Analytics"], route_class=TracedRoute)

Sort = Literal["number", "title", "project", "status", "created", "time", "cost"]


@router.get("/coding", summary="The coding tasks of every project: totals, and a page of the tasks")
async def coding(workspace_id: str, me: Me, r: Repo, project: str | None = None, since: date | None = None,
                 until: date | None = None, sort: Sort = "created", order: Literal["asc", "desc"] = "desc",
                 page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=100)] = 25) -> dict:
    ws = await member_of(workspace_id, me, r)
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can see analytics.")
    pr = projects.repo()
    names = {p.id: p.name for p in (await pr.projects(ws.id) if pr else [])
             if not projects.is_self(p) or projects.is_developer(me.email)}
    tasks = [t for t in await desk.repo().summaries(ws.id) if t.project_id in names]
    if project:
        tasks = [t for t in tasks if t.project_id == project]
    if since:
        tasks = [t for t in tasks if t.created_at.date() >= since]
    if until:
        tasks = [t for t in tasks if t.created_at.date() <= until]
    rows = [{"id": t.id, "projectId": t.project_id, "projectName": names[t.project_id], "number": t.number,
             "title": t.title, "status": t.status, "createdAt": t.created_at.isoformat(), **costs.summary_json(t)}
            for t in tasks]
    key = {"number": "number", "title": "title", "project": "projectName", "status": "status", "created": "createdAt",
           "time": "timeSeconds", "cost": "costUsd"}[sort]
    known = [x for x in rows if x[key] is not None]  # a task without data ("—") goes last, whichever way
    known.sort(key=lambda x: x[key].lower() if isinstance(x[key], str) and key != "createdAt" else x[key],
               reverse=order == "desc")
    rows = known + [x for x in rows if x[key] is None]
    return {"stats": costs.stats(tasks), "projects": [{"id": pid, "name": n} for pid, n in sorted(names.items(), key=lambda x: x[1].lower())],
            "tasks": rows[(page - 1) * size: page * size], "total": len(rows), "page": page, "size": size}
