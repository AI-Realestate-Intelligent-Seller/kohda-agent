"""All RAG SQL. Parameterized throughout; table and schema names come only from settings (validated identifiers).

Document versions are published atomically: the new version's chunks are written, then the document's active_version
moves to it and the older chunks are deleted, all in one transaction. A failure anywhere leaves the previous version
searchable and untouched.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from .access import Scope, document_filter, hub_tables
from .chunking import Chunk
from .db import Names


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def vec(v: list[float] | None) -> str | None:
    return None if v is None else "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def parse_vec(text: Any) -> list[float] | None:
    if text is None:
        return None
    if isinstance(text, list):
        return [float(x) for x in text]
    return [float(x) for x in str(text).strip("[]").split(",") if x]


@dataclass
class Filters:
    knowledge_base: str | None = None   # slug
    category: str | None = None
    document_type: str | None = None
    source_type: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    module: str | None = None
    updated_after: datetime | None = None
    updated_before: datetime | None = None
    document_ids: list[str] | None = None

    def sql(self, schema: str, d: str = "d") -> tuple[str, list[Any]]:
        where: list[str] = []
        params: list[Any] = []
        joins = f"(select kb.slug, kb.category, s.source_type from {schema}.sources s join {schema}.knowledge_bases kb on kb.id = s.knowledge_base_id where s.id = {d}.source_id)"
        if self.knowledge_base:
            where.append(f"(select slug from {joins} x) = %s")
            params.append(self.knowledge_base)
        if self.category:
            where.append(f"(select category from {joins} x) = %s")
            params.append(self.category)
        if self.source_type:
            where.append(f"(select source_type from {joins} x) = %s")
            params.append(self.source_type)
        for col, val in (("document_type", self.document_type), ("entity_type", self.entity_type), ("entity_id", self.entity_id)):
            if val:
                where.append(f"{d}.{col} = %s")
                params.append(val)
        if self.module:
            where.append(f"{d}.metadata->>'module' = %s")
            params.append(self.module)
        if self.updated_after:
            where.append(f"{d}.updated_at >= %s")
            params.append(self.updated_after)
        if self.updated_before:
            where.append(f"{d}.updated_at < %s")
            params.append(self.updated_before)
        if self.document_ids:
            where.append(f"{d}.id = any(%s)")
            params.append(list(self.document_ids))
        return (" and ".join(where) or "true"), params


TOKEN = re.compile(r"[a-z0-9]+")


def or_query(text: str) -> str:
    """A to_tsquery string matching any of the words (stemmed by Postgres). Only [a-z0-9] words reach SQL."""
    words = [w for w in TOKEN.findall(text.lower()) if len(w) > 1][:32]
    return " | ".join(dict.fromkeys(words))


def like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


CHUNK_COLS = """c.id, c.document_id, c.document_version, c.chunk_index, c.content, c.section_title, c.page_number, c.token_count,
  d.title, d.document_type, d.source_url, d.entity_type, d.entity_id, d.metadata as doc_metadata, d.updated_at as doc_updated_at,
  d.source_id"""


class RagStore:
    def __init__(self, pool: Any, names: Names):
        self.pool = pool
        self.n = names

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def _one(self, sql: str, *args: Any) -> dict | None:
        rows = await self._all(sql, *args)
        return rows[0] if rows else None

    # ---------------------------------------------------------------- knowledge bases and sources

    async def ensure_kb(self, org: str, slug: str, name: str, category: str, description: str = "", configuration: dict | None = None) -> str:
        row = await self._one(
            f"""insert into {self.n.t('knowledge_bases')} (id, organization_id, name, slug, description, category, configuration)
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict (organization_id, slug) do update set updated_at = {self.n.t('knowledge_bases')}.updated_at
                returning id""",
            new_id("kb"), org, name, slug, description, category, Jsonb(configuration or {}))
        return row["id"]

    async def ensure_source(self, org: str, kb_id: str, source_type: str, name: str, reference: str = "", configuration: dict | None = None,
                            sync_frequency: str = "scheduled") -> str:
        row = await self._one(
            f"""insert into {self.n.t('sources')} (id, knowledge_base_id, organization_id, source_type, name, source_reference, configuration, sync_frequency)
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                on conflict (organization_id, knowledge_base_id, source_type, source_reference) do update set name = excluded.name
                returning id""",
            new_id("src"), kb_id, org, source_type, name, reference, Jsonb(configuration or {}), sync_frequency)
        return row["id"]

    async def knowledge_bases(self, org: str) -> list[dict]:
        return await self._all(
            f"""select kb.*, (select count(*) from {self.n.t('documents')} d join {self.n.t('sources')} s on s.id = d.source_id
                 where s.knowledge_base_id = kb.id and d.deleted_at is null)::int as documents
               from {self.n.t('knowledge_bases')} kb where kb.organization_id = %s order by kb.name""", org)

    async def update_kb(self, org: str, kb_id: str, fields: dict) -> dict | None:
        allowed = {k: v for k, v in fields.items() if k in ("name", "description", "category", "is_active", "configuration")}
        if not allowed:
            return await self._one(f"select * from {self.n.t('knowledge_bases')} where id = %s and organization_id = %s", kb_id, org)
        sets = ", ".join(f"{k} = %s" for k in allowed)
        vals = [Jsonb(v) if k == "configuration" else v for k, v in allowed.items()]
        return await self._one(f"update {self.n.t('knowledge_bases')} set {sets}, updated_at = now() where id = %s and organization_id = %s returning *",
                               *vals, kb_id, org)

    async def sources(self, org: str) -> list[dict]:
        return await self._all(
            f"""select s.*, kb.name as knowledge_base, kb.slug as knowledge_base_slug,
                  (select count(*) from {self.n.t('documents')} d where d.source_id = s.id and d.deleted_at is null)::int as documents,
                  (select count(*) from {self.n.t('documents')} d where d.source_id = s.id and d.status = 'failed' and d.deleted_at is null)::int as failed
               from {self.n.t('sources')} s join {self.n.t('knowledge_bases')} kb on kb.id = s.knowledge_base_id
               where s.organization_id = %s order by kb.name, s.name""", org)

    async def source(self, org: str, source_id: str) -> dict | None:
        return await self._one(
            f"""select s.*, kb.slug as knowledge_base_slug, kb.category from {self.n.t('sources')} s
                join {self.n.t('knowledge_bases')} kb on kb.id = s.knowledge_base_id where s.id = %s and s.organization_id = %s""", source_id, org)

    async def set_source(self, source_id: str, **fields: Any) -> None:
        allowed = {k: v for k, v in fields.items() if k in ("status", "last_error", "last_synced_at", "last_successful_sync_at", "is_active", "sync_frequency")}
        if allowed:
            await self._all(f"update {self.n.t('sources')} set {', '.join(f'{k} = %s' for k in allowed)}, updated_at = now() where id = %s",
                            *allowed.values(), source_id)

    # ---------------------------------------------------------------- documents and versions

    async def document_by_identity(self, source_id: str, identifier: str) -> dict | None:
        return await self._one(f"select * from {self.n.t('documents')} where source_id = %s and source_identifier = %s", source_id, identifier)

    async def document(self, org: str, document_id: str) -> dict | None:
        return await self._one(f"select * from {self.n.t('documents')} where id = %s and organization_id = %s", document_id, org)

    async def identities(self, source_id: str) -> dict[str, dict]:
        rows = await self._all(
            f"select id, source_identifier, content_hash, index_config, status, deleted_at, metadata from {self.n.t('documents')} where source_id = %s", source_id)
        return {r["source_identifier"]: r for r in rows}

    async def reusable_embeddings(self, hashes: list[str], model: str, dims: int) -> dict[str, list[float]]:
        """Embeddings already made for exactly this text with this model and size (never across models)."""
        if not hashes:
            return {}
        rows = await self._all(
            f"""select distinct on (content_hash) content_hash, embedding::text as e from {self.n.t('document_chunks')}
                where content_hash = any(%s) and embedding_model = %s and embedding_dimensions = %s and embedding is not null""",
            list(set(hashes)), model, dims)
        return {r["content_hash"]: parse_vec(r["e"]) for r in rows}

    async def publish(self, *, org: str, source_id: str, identifier: str, title: str, document_type: str, content: str,
                      content_hash: str, index_config: str, metadata: dict, visibility: str, source_url: str | None,
                      entity_type: str | None, entity_id: str | None, chunks: list[tuple[Chunk, str, str, list[float] | None]],
                      model: str | None, dims: int | None, permissions: list[tuple[str, str]]) -> tuple[str, int]:
        """Writes a new version of the document (creating it the first time) and makes it the one searched.
        chunks: (chunk, contextual text, its hash, embedding or None). Returns (document id, version)."""
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                f"""insert into {self.n.t('documents')} (id, organization_id, source_id, title, document_type, source_identifier, status)
                    values (%s, %s, %s, %s, %s, %s, 'pending')
                    on conflict (organization_id, source_id, source_identifier) do update set updated_at = now()
                    returning id, version""",
                (new_id("doc"), org, source_id, title, document_type, identifier))
            row = await cur.fetchone()
            # Lock the document row: two writers of the same document publish one after the other, never interleaved.
            cur = await conn.execute(f"select id, version from {self.n.t('documents')} where id = %s for update", (row["id"],))
            row = await cur.fetchone()
            doc_id, version = row["id"], int(row["version"]) + 1
            for c, ctx, h, emb in chunks:
                await conn.execute(
                    f"""insert into {self.n.t('document_chunks')} (id, organization_id, document_id, document_version, chunk_index, content,
                          contextual_content, embedding, embedding_model, embedding_dimensions, token_count, content_hash, section_title, page_number, metadata)
                        values (%s, %s, %s, %s, %s, %s, %s, %s::{self.n.vector}, %s, %s, %s, %s, %s, %s, %s)""",
                    (new_id("chk"), org, doc_id, version, c.index, c.content, ctx, vec(emb), model if emb else None, dims if emb else None,
                     c.token_count, h, c.section_title, c.page_number, Jsonb(c.metadata)))
            await conn.execute(
                f"""update {self.n.t('documents')} set title = %s, document_type = %s, content = %s, content_hash = %s, version = %s,
                      active_version = %s, metadata = %s, visibility = %s, source_url = %s, entity_type = %s, entity_id = %s,
                      status = 'indexed', last_error = null, index_config = %s, indexed_at = now(), updated_at = now(), deleted_at = null
                    where id = %s""",
                (title, document_type, content, content_hash, version, version, Jsonb(metadata), visibility, source_url,
                 entity_type, entity_id, index_config, doc_id))
            await conn.execute(f"delete from {self.n.t('document_chunks')} where document_id = %s and document_version <> %s", (doc_id, version))
            await conn.execute(f"delete from {self.n.t('document_permissions')} where document_id = %s", (doc_id,))
            for ptype, pid in permissions:
                await conn.execute(
                    f"insert into {self.n.t('document_permissions')} (organization_id, document_id, principal_type, principal_id) values (%s, %s, %s, %s) on conflict do nothing",
                    (org, doc_id, ptype, pid))
        return doc_id, version

    async def touch_document(self, doc_id: str, metadata: dict, visibility: str, permissions: list[tuple[str, str]], title: str) -> None:
        """Unchanged text, changed access or title: update those without re-embedding."""
        async with self.pool.connection() as conn, conn.transaction():
            row = await (await conn.execute(f"select organization_id from {self.n.t('documents')} where id = %s", (doc_id,))).fetchone()
            await conn.execute(f"update {self.n.t('documents')} set metadata = %s, visibility = %s, title = %s, updated_at = now() where id = %s",
                               (Jsonb(metadata), visibility, title, doc_id))
            await conn.execute(f"delete from {self.n.t('document_permissions')} where document_id = %s", (doc_id,))
            for ptype, pid in permissions:
                await conn.execute(
                    f"insert into {self.n.t('document_permissions')} (organization_id, document_id, principal_type, principal_id) values (%s, %s, %s, %s) on conflict do nothing",
                    (row["organization_id"], doc_id, ptype, pid))

    async def mark_failed(self, source_id: str, identifier: str, org: str, title: str, document_type: str, error: str) -> None:
        """The newest attempt failed. A document that was indexed before stays searchable as it was."""
        await self._all(
            f"""insert into {self.n.t('documents')} (id, organization_id, source_id, title, document_type, source_identifier, status, last_error)
                values (%s, %s, %s, %s, %s, %s, 'failed', %s)
                on conflict (organization_id, source_id, source_identifier) do update
                  set last_error = excluded.last_error, updated_at = now(),
                      status = case when {self.n.t('documents')}.active_version is null then 'failed' else {self.n.t('documents')}.status end""",
            new_id("doc"), org, source_id, title, document_type, identifier, error[:1000])

    async def retire(self, source_id: str, identifiers: list[str]) -> int:
        """Documents whose source record is gone: out of every search now, chunks removed."""
        if not identifiers:
            return 0
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                f"""update {self.n.t('documents')} set status = 'deleted', deleted_at = now(), active_version = null, updated_at = now()
                    where source_id = %s and source_identifier = any(%s) and deleted_at is null returning id""", (source_id, identifiers))
            ids = [r["id"] for r in await cur.fetchall()]
            if ids:
                await conn.execute(f"delete from {self.n.t('document_chunks')} where document_id = any(%s)", (ids,))
        return len(ids)

    async def delete_document(self, org: str, doc_id: str) -> bool:
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                f"""update {self.n.t('documents')} set status = 'deleted', deleted_at = now(), active_version = null, updated_at = now()
                    where id = %s and organization_id = %s returning id""", (doc_id, org))
            gone = bool(await cur.fetchall())
            await conn.execute(f"delete from {self.n.t('document_chunks')} where document_id = %s", (doc_id,))
        return gone

    async def documents(self, org: str, *, source_id: str | None = None, status: str | None = None, q: str | None = None, limit: int = 100, offset: int = 0) -> list[dict]:
        where, params = ["d.organization_id = %s"], [org]
        if source_id:
            where.append("d.source_id = %s")
            params.append(source_id)
        if status:
            where.append("d.status = %s")
            params.append(status)
        else:
            where.append("d.deleted_at is null")
        if q:
            where.append("(d.title ilike %s or d.source_identifier ilike %s)")
            params += [f"%{like_escape(q)}%"] * 2
        return await self._all(
            f"""select d.id, d.title, d.document_type, d.source_identifier, d.source_url, d.entity_type, d.entity_id, d.version, d.active_version,
                  d.visibility, d.status, d.last_error, d.indexed_at, d.updated_at, d.source_id, s.name as source_name, length(d.content) as chars,
                  (select count(*) from {self.n.t('document_chunks')} c where c.document_id = d.id and c.document_version = d.active_version)::int as chunks
                from {self.n.t('documents')} d join {self.n.t('sources')} s on s.id = d.source_id
                where {' and '.join(where)} order by d.updated_at desc limit %s offset %s""", *params, limit, offset)

    async def document_chunks(self, doc_id: str) -> list[dict]:
        return await self._all(
            f"""select c.id, c.chunk_index, c.content, c.contextual_content, c.section_title, c.page_number, c.token_count, c.embedding_model,
                  c.embedding is not null as embedded, c.document_version
                from {self.n.t('document_chunks')} c join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version
                where c.document_id = %s order by c.chunk_index""", doc_id)

    async def permissions(self, doc_id: str) -> list[dict]:
        return await self._all(f"select principal_type, principal_id from {self.n.t('document_permissions')} where document_id = %s", doc_id)

    async def missing_embeddings(self, org: str, model: str, limit: int = 500) -> list[dict]:
        return await self._all(
            f"""select c.id, c.contextual_content, c.content_hash from {self.n.t('document_chunks')} c
                join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version
                where c.organization_id = %s and (c.embedding is null or c.embedding_model is distinct from %s) limit %s""", org, model, limit)

    async def set_embeddings(self, rows: list[tuple[str, list[float]]], model: str, dims: int) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            for chunk_id, emb in rows:
                await conn.execute(
                    f"update {self.n.t('document_chunks')} set embedding = %s::{self.n.vector}, embedding_model = %s, embedding_dimensions = %s where id = %s",
                    (vec(emb), model, dims, chunk_id))

    # ---------------------------------------------------------------- search (always filtered by access)

    async def search_vector(self, scope: Scope, query_vec: list[float], model: str, k: int, filters: Filters) -> list[dict]:
        access, aparams = document_filter(scope, hub_tables(), self.n.schema)
        fsql, fparams = filters.sql(self.n.schema)
        q = vec(query_vec)
        async with self.pool.connection() as conn, conn.transaction():
            # pgvector 0.8: keep scanning the HNSW graph until enough rows pass the filters (restrictive access or
            # filters don't starve the results); ef_search a bit higher than the default for recall.
            await conn.execute("set local hnsw.iterative_scan = relaxed_order")
            await conn.execute("set local hnsw.ef_search = 100")
            cur = await conn.execute(
                f"""select {CHUNK_COLS}, 1 - (c.embedding {self.n.cosine} %s::{self.n.vector}) as similarity
                    from {self.n.t('document_chunks')} c join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version
                    where c.organization_id = %s and c.embedding is not null and c.embedding_model = %s and {access} and {fsql}
                    order by c.embedding {self.n.cosine} %s::{self.n.vector} limit %s""",
                (q, scope.organization_id, model, *aparams, *fparams, q, k))
            return list(await cur.fetchall())

    async def search_keyword(self, scope: Scope, text: str, k: int, filters: Filters) -> list[dict]:
        query = or_query(text)
        if not query:
            return []
        access, aparams = document_filter(scope, hub_tables(), self.n.schema)
        fsql, fparams = filters.sql(self.n.schema)
        return await self._all(
            f"""select {CHUNK_COLS}, ts_rank_cd(c.search_vector, q) as rank
                from {self.n.t('document_chunks')} c join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version,
                     to_tsquery('english', %s) q
                where c.organization_id = %s and c.search_vector @@ q and {access} and {fsql}
                order by rank desc limit %s""",
            query, scope.organization_id, *aparams, *fparams, k)

    async def search_exact(self, scope: Scope, terms: list[str], k: int, filters: Filters) -> list[dict]:
        """Chunks containing an identifier word for word (MLS number, address, route, function name)."""
        if not terms:
            return []
        access, aparams = document_filter(scope, hub_tables(), self.n.schema)
        fsql, fparams = filters.sql(self.n.schema)
        likes = " or ".join(["c.contextual_content ilike %s"] * len(terms))
        return await self._all(
            f"""select {CHUNK_COLS}, 1.0 as rank
                from {self.n.t('document_chunks')} c join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version
                where c.organization_id = %s and ({likes}) and {access} and {fsql}
                order by d.updated_at desc, c.chunk_index limit %s""",
            scope.organization_id, *[f"%{like_escape(t)}%" for t in terms], *aparams, *fparams, k)

    async def readable_chunks(self, scope: Scope, doc_id: str, indexes: list[int] | None = None) -> list[dict]:
        """Chunks of one document (all, or these indexes), only if the person may read it."""
        access, aparams = document_filter(scope, hub_tables(), self.n.schema)
        extra, params = ("and c.chunk_index = any(%s)", [indexes]) if indexes is not None else ("", [])
        return await self._all(
            f"""select {CHUNK_COLS} from {self.n.t('document_chunks')} c
                join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version
                where d.id = %s and c.organization_id = %s and {access} {extra} order by c.chunk_index""",
            doc_id, scope.organization_id, *aparams, *params)

    # ---------------------------------------------------------------- logs, jobs, stats

    async def log_retrieval(self, row: dict) -> None:
        cols = list(row)
        await self._all(
            f"insert into {self.n.t('retrieval_logs')} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
            *[Jsonb(v) if isinstance(v, (list, dict)) else v for v in row.values()])

    async def retrieval_logs(self, org: str, limit: int = 100) -> list[dict]:
        return await self._all(
            f"""select l.id, l.request_id, l.conversation_id, l.user_id, l.channel, l.strategy, l.query_chars, l.document_ids, l.chunk_ids,
                  l.scores, l.duration_ms, l.context_tokens, l.embedding_tokens, l.rerank_tokens, l.cache_status, l.error, l.created_at
                from {self.n.t('retrieval_logs')} l where l.organization_id = %s order by l.created_at desc limit %s""", org, limit)

    async def add_job(self, org: str, job_type: str, *, source_id: str | None = None, document_id: str | None = None,
                      payload: dict | None = None, dry_run: bool = False, created_by: str | None = None) -> str:
        """Queues a job unless the same one is already waiting (event storms collapse into one job)."""
        same = await self._one(
            f"""select id from {self.n.t('sync_jobs')} where organization_id = %s and job_type = %s and status = 'pending'
                and source_id is not distinct from %s and document_id is not distinct from %s and payload = %s and dry_run = %s limit 1""",
            org, job_type, source_id, document_id, Jsonb(payload or {}), dry_run)
        if same:
            return same["id"]
        job_id = new_id("job")
        await self._all(
            f"""insert into {self.n.t('sync_jobs')} (id, organization_id, source_id, document_id, job_type, payload, dry_run, created_by)
                values (%s, %s, %s, %s, %s, %s, %s, %s)""", job_id, org, source_id, document_id, job_type, Jsonb(payload or {}), dry_run, created_by)
        return job_id

    async def claim_job(self, org: str) -> dict | None:
        """The oldest due job, marked running. skip locked: several Kohda instances never take the same job."""
        return await self._one(
            f"""update {self.n.t('sync_jobs')} set status = 'running', started_at = now(), attempt_count = attempt_count + 1
                where id = (select id from {self.n.t('sync_jobs')} where organization_id = %s and status = 'pending' and run_after <= now()
                            order by created_at for update skip locked limit 1)
                returning *""", org)

    async def finish_job(self, job_id: str, status: str, **counts: Any) -> None:
        sets = ["status = %s"] + ([] if status == "running" else ["finished_at = now()"])
        vals: list[Any] = [status]
        for k in ("processed_documents", "skipped_documents", "generated_chunks", "embedding_tokens"):
            if k in counts:
                sets.append(f"{k} = %s")
                vals.append(counts[k])
        if "errors" in counts:
            sets.append("errors = %s")
            vals.append(Jsonb(counts["errors"][:50]))
        if "cursor" in counts:
            sets.append("cursor = %s")
            vals.append(Jsonb(counts["cursor"]))
        if "payload" in counts:
            sets.append("payload = %s")
            vals.append(Jsonb(counts["payload"]))
        await self._all(f"update {self.n.t('sync_jobs')} set {', '.join(sets)} where id = %s", *vals, job_id)

    async def retry_job(self, org: str, job_id: str, delay_seconds: int = 0) -> bool:
        return bool(await self._all(
            f"""update {self.n.t('sync_jobs')} set status = 'pending', run_after = now() + make_interval(secs => %s), finished_at = null
                where id = %s and organization_id = %s and status in ('failed', 'cancelled', 'running') returning id""", delay_seconds, job_id, org))

    async def requeue_stale(self, minutes: int = 30) -> int:
        """Jobs left 'running' by a Kohda that stopped mid-way go back in the queue (resumed from their cursor)."""
        rows = await self._all(
            f"""update {self.n.t('sync_jobs')} set status = 'pending' where status = 'running' and started_at < now() - make_interval(mins => %s)
                and attempt_count < 5 returning id""", minutes)
        return len(rows)

    async def jobs(self, org: str, limit: int = 100) -> list[dict]:
        return await self._all(
            f"""select j.*, s.name as source_name from {self.n.t('sync_jobs')} j left join {self.n.t('sources')} s on s.id = j.source_id
                where j.organization_id = %s order by j.created_at desc limit %s""", org, limit)

    async def stats(self, org: str, days: int = 30) -> dict:
        row = await self._one(
            f"""select
                 (select count(*) from {self.n.t('knowledge_bases')} where organization_id = %s)::int as knowledge_bases,
                 (select count(*) from {self.n.t('documents')} where organization_id = %s and deleted_at is null)::int as documents,
                 (select count(*) from {self.n.t('documents')} where organization_id = %s and status = 'indexed' and deleted_at is null)::int as indexed,
                 (select count(*) from {self.n.t('documents')} where organization_id = %s and status = 'failed' and deleted_at is null)::int as failed_documents,
                 (select count(*) from {self.n.t('document_chunks')} c join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version where c.organization_id = %s)::int as chunks,
                 (select count(*) from {self.n.t('document_chunks')} c join {self.n.t('documents')} d on d.id = c.document_id and c.document_version = d.active_version where c.organization_id = %s and c.embedding is null)::int as chunks_without_embedding,
                 (select count(*) from {self.n.t('sync_jobs')} where organization_id = %s and status in ('pending', 'running'))::int as pending_jobs,
                 (select count(*) from {self.n.t('sync_jobs')} where organization_id = %s and status = 'failed')::int as failed_jobs,
                 (select max(last_successful_sync_at) from {self.n.t('sources')} where organization_id = %s) as last_sync,
                 (select count(*) from {self.n.t('retrieval_logs')} where organization_id = %s and created_at > now() - make_interval(days => %s))::int as retrievals,
                 (select coalesce(avg(duration_ms), 0)::int from {self.n.t('retrieval_logs')} where organization_id = %s and created_at > now() - make_interval(days => %s)) as avg_retrieval_ms,
                 (select coalesce(sum(embedding_tokens), 0)::bigint from {self.n.t('sync_jobs')} where organization_id = %s and created_at > now() - make_interval(days => %s)) as indexing_tokens,
                 (select coalesce(sum(embedding_tokens), 0)::bigint from {self.n.t('retrieval_logs')} where organization_id = %s and created_at > now() - make_interval(days => %s)) as query_tokens,
                 (select coalesce(sum(rerank_tokens), 0)::bigint from {self.n.t('retrieval_logs')} where organization_id = %s and created_at > now() - make_interval(days => %s)) as rerank_tokens,
                 (select count(*) filter (where cache_status = 'hit') from {self.n.t('retrieval_logs')} where organization_id = %s and created_at > now() - make_interval(days => %s))::int as cache_hits""",
            *([org] * 9), org, days, org, days, org, days, org, days, org, days, org, days)
        return dict(row or {})


def dumps(value: Any) -> str:
    return json.dumps(value, default=str)
