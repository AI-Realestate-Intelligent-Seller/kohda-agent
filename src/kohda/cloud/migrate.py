"""Applies cloud/migrations/*.sql in order, once each (recorded in cloud.schema_migrations). Additive only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

MIGRATIONS = Path(__file__).with_name("migrations")


def pending_files() -> list[Path]:
    return sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql"))


async def applied(conn: Any) -> set[str]:
    cur = await conn.execute("select to_regclass('cloud.schema_migrations') as t")
    if not (await cur.fetchone())["t"]:
        return set()
    cur = await conn.execute("select version from cloud.schema_migrations")
    return {row["version"] for row in await cur.fetchall()}


async def migrate(conn: Any, *, dry_run: bool = False) -> list[str]:
    """The migrations applied now (or, with dry_run, the ones that would be)."""
    done = await applied(conn)
    todo = [f for f in pending_files() if f.stem not in done]
    if dry_run:
        return [f.stem for f in todo]
    for f in todo:
        async with conn.transaction():
            await run(conn, f.stem, f.read_text(encoding="utf-8"))
    return [f.stem for f in todo]


async def run(conn: Any, version: str, sql: str) -> None:
    """One migration and its record, in the caller's transaction. (Also what the coding desk's Approve runs: coding/migrations.py.)"""
    await conn.execute(sql)
    await conn.execute("create table if not exists cloud.schema_migrations (version text primary key,"
                       " applied_at timestamptz not null default now())")
    await conn.execute("alter table cloud.schema_migrations enable row level security")
    await conn.execute("insert into cloud.schema_migrations (version) values (%s) on conflict do nothing", (version,))
