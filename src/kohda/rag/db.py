"""The RAG tables' connection and migrations. RAG uses Kohda's own Postgres pool (KOHDA_DATABASE_URL), whose search_path
is `kohda,public`; every RAG table is written schema-qualified, and pgvector's type and operators are qualified with the
schema the extension lives in (found at startup), so they resolve whatever the search_path is."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from importlib import resources
from typing import Any

from kohda.rag.config import rag_settings

log = logging.getLogger("kohda.rag")

MIGRATIONS = ("0001_ai_schema",)


@dataclass(frozen=True)
class Names:
    """Where things are: the RAG schema and pgvector's schema."""

    schema: str
    vector_schema: str

    def t(self, table: str) -> str:
        return f"{self.schema}.{table}"

    @property
    def vector(self) -> str:
        return f"{self.vector_schema}.vector"

    @property
    def cosine(self) -> str:
        """The cosine distance operator, qualified (works even when pgvector isn't on the search_path)."""
        return f"OPERATOR({self.vector_schema}.<=>)"


async def vector_schema(conn: Any) -> str | None:
    cur = await conn.execute(
        "select n.nspname as s from pg_extension e join pg_namespace n on n.oid = e.extnamespace where e.extname = 'vector'")
    row = await cur.fetchone()
    if not row:
        return None
    return row["s"] if isinstance(row, dict) else row[0]


def _sql(name: str, names: Names, dims: int) -> str:
    text = resources.files("kohda.rag").joinpath("migrations", f"{name}.sql").read_text(encoding="utf-8")
    return text.replace("{schema}", names.schema).replace("{vs}", names.vector_schema).replace("{dims}", str(int(dims)))


async def applied(conn: Any, schema: str) -> list[str]:
    cur = await conn.execute("select to_regclass(%s) as t", (f"{schema}.schema_migrations",))
    row = await cur.fetchone()
    if not (row["t"] if isinstance(row, dict) else row[0]):
        return []
    cur = await conn.execute(f"select version from {schema}.schema_migrations order by version")
    return [r["version"] if isinstance(r, dict) else r[0] for r in await cur.fetchall()]


async def migrate(conn: Any, *, dry_run: bool = False) -> list[str]:
    """Applies the migrations not applied yet, each in one transaction. Returns their names."""
    s = rag_settings()
    vs = await vector_schema(conn)
    if not vs:
        raise RuntimeError("The pgvector extension isn't installed in this database (create extension vector).")
    names = Names(s.schema, vs)
    done = set(await applied(conn, s.schema))
    todo = [m for m in MIGRATIONS if m not in done]
    if dry_run:
        return todo
    from kohda.storage.store import (
        SCHEMA_SQL,  # kohda.usage must exist before 0001 extends it
    )

    await conn.execute(SCHEMA_SQL)
    for name in todo:
        async with conn.transaction():
            await conn.execute(_sql(name, names, s.embedding_dimensions))
            await conn.execute(f"insert into {s.schema}.schema_migrations (version) values (%s) on conflict do nothing", (name,))
        log.info("RAG migration %s applied", name)
    return todo


async def rollback(conn: Any, name: str) -> None:
    s = rag_settings()
    vs = await vector_schema(conn) or "public"
    async with conn.transaction():
        await conn.execute(_sql(f"{name}.down", Names(s.schema, vs), s.embedding_dimensions))


async def ready(conn: Any) -> tuple[Names | None, str | None]:
    """(names, None) when the RAG schema is migrated and pgvector is there, else (None, why)."""
    s = rag_settings()
    vs = await vector_schema(conn)
    if not vs:
        return None, "pgvector isn't installed"
    missing = [m for m in MIGRATIONS if m not in set(await applied(conn, s.schema))]
    if missing:
        return None, f"RAG migrations not applied ({', '.join(missing)}): run `uv run kohda-rag migrate`"
    cur = await conn.execute(
        "select format_type(a.atttypid, a.atttypmod) as t from pg_attribute a where a.attrelid = %s::regclass and a.attname = 'embedding'",
        (f"{s.schema}.document_chunks",))
    row = await cur.fetchone()
    declared = row["t"] if isinstance(row, dict) else row[0]
    m = re.search(r"\((\d+)\)", declared or "")
    if m and int(m.group(1)) != s.embedding_dimensions:
        return None, (f"The index holds {m.group(1)}-dimension vectors but RAG_EMBEDDING_DIMENSIONS is "
                      f"{s.embedding_dimensions}: see docs/kohda-rag/troubleshooting.md (embedding model migration)")
    return Names(s.schema, vs), None
