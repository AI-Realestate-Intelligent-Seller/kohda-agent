"""A project's own database (owners and admins only, never from an app's chat panel):

  GET    /workspaces/{id}/projects/{pid}/database   what's connected, and the last changes Kohda made there
  PUT    /workspaces/{id}/projects/{pid}/database   {secret: the connection string, allowChanges}: tried first, then saved
  PATCH  /workspaces/{id}/projects/{pid}/database   {allowChanges}
  DELETE /workspaces/{id}/projects/{pid}/database   disconnect: the saved password is deleted

The password is never sent back."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud.models import User
from kohda.cloud.security import Me, Repo, member_of
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.database import chat as databases
from kohda.database import connect
from kohda.database.repository import DatabaseRepo
from kohda.projects import service as projects

router = APIRouter(prefix="/workspaces/{workspace_id}/projects/{project_id}/database", tags=["Project database"],
                   route_class=TracedRoute)


class ConnectBody(BaseModel):
    secret: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]
    allowChanges: bool = True  # noqa: N815


class ChangesBody(BaseModel):
    allowChanges: bool  # noqa: N815


async def _managed(workspace_id: str, project_id: str, me: User, r: Repo) -> DatabaseRepo:
    ws = await member_of(workspace_id, me, r)
    pr, repo = projects.repo(), databases.repo()
    if not pr or not repo or not await pr.project(ws.id, project_id):
        raise KohdaError(404, "not_found", "No such project.")
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can use the project's database.")
    return repo


async def _view(repo: DatabaseRepo, project_id: str, tables: int | None = None) -> dict:
    db = await repo.get(project_id)
    changes = [{"by": c.user_name, "summary": c.summary, "sql": c.sql, "rows": c.row_count, "at": c.created_at.isoformat()}
               for c in await repo.changes(project_id, 20)]
    return {"database": {"host": db.host, "port": db.port, "name": db.dbname, "user": db.username,
                         "allowChanges": db.allow_changes, "updatedAt": db.updated_at.isoformat()} if db else None,
            "changes": changes, **({"tables": tables} if tables is not None else {})}


@router.get("")
async def read(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    return await _view(await _managed(workspace_id, project_id, me, r), project_id)


@router.put("")
async def save(workspace_id: str, project_id: str, body: ConnectBody, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    if not settings().token_key:
        raise KohdaError(501, "not_available", "KOHDA_TOKEN_KEY isn't set on this Kohda, so passwords can't be kept.")
    try:
        params = connect.parse(body.secret)
        found = await connect.tables(params)
    except connect.DbError as e:
        raise KohdaError(400, "cannot_connect", str(e)) from None
    await repo.save(project_id, params, body.allowChanges, me.id)
    return await _view(repo, project_id, len(found))


@router.patch("")
async def change(workspace_id: str, project_id: str, body: ChangesBody, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    await repo.set_allow_changes(project_id, body.allowChanges)
    return await _view(repo, project_id)


@router.delete("")
async def disconnect(workspace_id: str, project_id: str, me: Me, r: Repo) -> dict:
    repo = await _managed(workspace_id, project_id, me, r)
    await repo.delete(project_id)
    return await _view(repo, project_id)
