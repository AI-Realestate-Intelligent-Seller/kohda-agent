"""Where a project's database connection and the changes made through it are kept: Postgres (cloud.*) or memory."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Protocol

from kohda.cloud.models import now
from kohda.core.config import settings


@dataclass(frozen=True)
class Database:
    """What may be shown. How to connect (the password) is only ever read by `secret`."""

    project_id: str
    host: str
    port: int
    dbname: str
    username: str
    allow_changes: bool
    updated_at: datetime
    engine: str = "postgresql"
    via_app: bool = False  # through the app's own server (bridge.py), not a connection string

    @property
    def label(self) -> str:
        return f"{self.dbname} on {self.host}"


@dataclass(frozen=True)
class Change:
    user_name: str
    summary: str
    sql: str
    row_count: int
    created_at: datetime


@dataclass
class DataLink:
    """Connecting through the app (auto.py): how far it is."""

    project_id: str
    task_id: str | None = None
    user_id: str | None = None
    path: str = ""
    addresses: list[str] = field(default_factory=list)
    state: str = "building"  # building, waiting, connected, off
    error: str = ""
    tried_at: datetime | None = None
    updated_at: datetime | None = None


class DatabaseRepo(Protocol):
    async def link(self, project_id: str) -> DataLink | None: ...
    async def save_link(self, link: DataLink) -> None: ...
    async def get(self, project_id: str) -> Database | None: ...
    async def secret(self, project_id: str) -> dict[str, Any] | None: ...
    async def save(self, project_id: str, secret: dict[str, Any], allow_changes: bool, user_id: str | None) -> None: ...
    async def set_allow_changes(self, project_id: str, allow: bool) -> None: ...
    async def delete(self, project_id: str) -> None: ...
    async def add_change(self, project_id: str, user_id: str, user_name: str, summary: str, sql: str, rows: int) -> None: ...
    async def changes(self, project_id: str, limit: int) -> list[Change]: ...


def _key() -> str:
    key = settings().token_key
    if not key:
        raise RuntimeError("KOHDA_TOKEN_KEY is not set: database passwords can't be kept.")
    return key


class PostgresDatabaseRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def get(self, project_id: str) -> Database | None:
        rows = await self._all("select project_id, host, port, dbname, username, allow_changes, updated_at, engine, via_app"
                               " from cloud.project_databases where project_id = %s", project_id)
        return Database(**rows[0]) if rows else None

    async def secret(self, project_id: str) -> dict[str, Any] | None:
        rows = await self._all("select extensions.pgp_sym_decrypt(secret, %s) as s from cloud.project_databases"
                               " where project_id = %s", _key(), project_id)
        return json.loads(rows[0]["s"]) if rows else None

    async def save(self, project_id: str, secret: dict[str, Any], allow_changes: bool, user_id: str | None) -> None:
        await self._all(
            "insert into cloud.project_databases (project_id, secret, host, port, dbname, username, allow_changes, connected_by,"
            " engine, via_app) values (%s, extensions.pgp_sym_encrypt(%s, %s), %s, %s, %s, %s, %s, %s, %s, %s) on conflict (project_id) do update set"
            " secret = excluded.secret, host = excluded.host, port = excluded.port, dbname = excluded.dbname,"
            " username = excluded.username, allow_changes = excluded.allow_changes, connected_by = excluded.connected_by,"
            " engine = excluded.engine, via_app = excluded.via_app, updated_at = now()", project_id, json.dumps(secret), _key(), secret["host"], secret["port"], secret["dbname"],
            secret["user"], allow_changes, user_id, secret.get("engine", "postgresql"), secret.get("via") == "app")

    async def link(self, project_id: str) -> DataLink | None:
        rows = await self._all("select project_id, task_id, user_id, path, addresses, state, error, tried_at, updated_at"
                               " from cloud.project_data_links where project_id = %s", project_id)
        return DataLink(**rows[0]) if rows else None

    async def save_link(self, link: DataLink) -> None:
        link.updated_at = now()
        await self._all(
            "insert into cloud.project_data_links (project_id, task_id, user_id, path, addresses, state, error, tried_at, updated_at)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict (project_id) do update set task_id = excluded.task_id,"
            " user_id = excluded.user_id, path = excluded.path, addresses = excluded.addresses, state = excluded.state,"
            " error = excluded.error, tried_at = excluded.tried_at, updated_at = excluded.updated_at",
            link.project_id, link.task_id, link.user_id, link.path, link.addresses, link.state, link.error, link.tried_at, link.updated_at)

    async def set_allow_changes(self, project_id: str, allow: bool) -> None:
        await self._all("update cloud.project_databases set allow_changes = %s, updated_at = now() where project_id = %s",
                        allow, project_id)

    async def delete(self, project_id: str) -> None:
        await self._all("delete from cloud.project_databases where project_id = %s", project_id)

    async def add_change(self, project_id: str, user_id: str, user_name: str, summary: str, sql: str, rows: int) -> None:
        await self._all("insert into cloud.project_database_changes (project_id, user_id, user_name, summary, sql, row_count)"
                        " values (%s, %s, %s, %s, %s, %s)", project_id, user_id, user_name, summary, sql, rows)

    async def changes(self, project_id: str, limit: int) -> list[Change]:
        rows = await self._all("select user_name, summary, sql, row_count, created_at from cloud.project_database_changes"
                               " where project_id = %s order by created_at desc, id desc limit %s", project_id, limit)
        return [Change(**r) for r in rows]


class MemoryDatabaseRepo:
    def __init__(self) -> None:
        self.rows: dict[str, tuple[Database, dict[str, Any]]] = {}
        self.log: dict[str, list[Change]] = {}
        self.links: dict[str, DataLink] = {}

    async def link(self, project_id: str) -> DataLink | None:
        return replace(self.links[project_id]) if project_id in self.links else None

    async def save_link(self, link: DataLink) -> None:
        link.updated_at = now()
        self.links[link.project_id] = replace(link)

    async def get(self, project_id: str) -> Database | None:
        return self.rows[project_id][0] if project_id in self.rows else None

    async def secret(self, project_id: str) -> dict[str, Any] | None:
        return dict(self.rows[project_id][1]) if project_id in self.rows else None

    async def save(self, project_id: str, secret: dict[str, Any], allow_changes: bool, user_id: str | None) -> None:
        shown = Database(project_id, secret["host"], secret["port"], secret["dbname"], secret["user"], allow_changes, now(),
                         secret.get("engine", "postgresql"), secret.get("via") == "app")
        self.rows[project_id] = (shown, dict(secret))

    async def set_allow_changes(self, project_id: str, allow: bool) -> None:
        if project_id in self.rows:
            shown, secret = self.rows[project_id]
            self.rows[project_id] = (replace(shown, allow_changes=allow), secret)

    async def delete(self, project_id: str) -> None:
        self.rows.pop(project_id, None)

    async def add_change(self, project_id: str, user_id: str, user_name: str, summary: str, sql: str, rows: int) -> None:
        self.log.setdefault(project_id, []).insert(0, Change(user_name, summary, sql, rows, now()))

    async def changes(self, project_id: str, limit: int) -> list[Change]:
        return self.log.get(project_id, [])[:limit]
