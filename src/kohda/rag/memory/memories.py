"""Long-term memory (RAG_MEMORY_ENABLED): Kohda's notes about a person, in ai.memories, found by meaning.

Without it, Kohda keeps its notes in kohda.memories and sends all of them with each question (unchanged behavior).
With it:
  - remember/forget write here; each note is embedded, so only the notes relevant to the question are sent (top
    RAG_MEMORY_TOP_K), plus how many others exist; search_memories finds the rest
  - the same note twice is stored once (hash); a near-identical one (similarity >= 0.92) replaces the old wording,
    which is how corrections ("I moved to Evanston") supersede what they contradict when phrased alike; otherwise
    Kohda is told to forget the old note (core.md) and the person can fix or delete any note themselves
  - notes can expire (RAG_MEMORY_RETENTION_DAYS, or per note)
  - always scoped to one person in one organization; never read in a shared Slack channel
  - never stored: anything that looks like a password, key, token, card or social security number

Only what the person said (via the remember tool, in their own conversation) becomes a memory; nothing is promoted
from retrieved documents or web pages.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from kohda.rag.access import Scope
from kohda.rag.config import rag_settings
from kohda.rag.embeddings import Embedder, EmbeddingError, content_hash
from kohda.rag.ingestion.sources import SECRET_LINE
from kohda.rag.store import RagStore, new_id, vec

MAX_MEMORIES = 200
SENSITIVE = re.compile(r"\b(?:\d[ -]?){13,19}\b|\b\d{3}-\d{2}-\d{4}\b|\b(password|passcode|pin code|api key|secret key|token)\b", re.IGNORECASE)
TYPES = ("note", "preference", "decision", "style", "workflow")


def refuse(content: str) -> str | None:
    """Why this can't be a memory, or None."""
    if SECRET_LINE.search(content) or SENSITIVE.search(content):
        return "That looks like a password, key, card or ID number: it isn't kept in memory."
    return None


class Memories:
    def __init__(self, store: RagStore, provider: Embedder | None):
        self.store, self.provider = store, provider
        self.t = store.n.t("memories")

    def _live(self) -> str:
        return "deleted_at is null and (expires_at is null or expires_at > now())"

    async def list(self, scope: Scope, limit: int = MAX_MEMORIES) -> list[dict]:
        return await self.store._all(
            f"""select id, memory_type, content, importance, entity_type, entity_id, source_message_id, expires_at, created_at, updated_at
                from {self.t} where organization_id = %s and user_id = %s and {self._live()} order by created_at limit %s""",
            scope.organization_id, scope.user_id, limit)

    async def count(self, scope: Scope) -> int:
        row = await self.store._one(f"select count(*)::int as n from {self.t} where organization_id = %s and user_id = %s and {self._live()}",
                                    scope.organization_id, scope.user_id)
        return int(row["n"]) if row else 0

    async def _embed(self, text: str) -> list[float] | None:
        if not self.provider:
            return None
        try:
            return (await self.provider.embed_documents([text])).vectors[0]
        except EmbeddingError:
            return None

    async def add(self, scope: Scope, content: str, memory_type: str = "note", source_message_id: str | None = None,
                  entity: tuple[str, str] | None = None, expires_days: int | None = None) -> tuple[str | None, str]:
        """(memory id, what happened: saved | already known | updated | refused reason)."""
        content = " ".join(content.split())[:300]
        why = refuse(content)
        if why:
            return None, why
        h = content_hash(content.lower())
        same = await self.store._one(f"select id from {self.t} where organization_id = %s and user_id = %s and content_hash = %s and deleted_at is null",
                                     scope.organization_id, scope.user_id, h)
        if same:
            return same["id"], "already known"
        emb = await self._embed(content)
        if emb is not None:
            near = await self.store._one(
                f"""select id, 1 - (embedding {self.store.n.cosine} %s::{self.store.n.vector}) as sim from {self.t}
                    where organization_id = %s and user_id = %s and {self._live()} and embedding is not null and embedding_model = %s
                    order by embedding {self.store.n.cosine} %s::{self.store.n.vector} limit 1""",
                vec(emb), scope.organization_id, scope.user_id, self.provider.model, vec(emb))
            if near and near["sim"] >= 0.92:
                await self.update(scope, near["id"], content, _emb=emb)
                return near["id"], "updated"
        if await self.count(scope) >= MAX_MEMORIES:
            return None, "Too many notes: forget an old one first."
        days = expires_days if expires_days is not None else (rag_settings().memory_retention_days or None)
        mid = new_id("mem")
        await self.store._all(
            f"""insert into {self.t} (id, organization_id, user_id, memory_type, content, content_hash, embedding, embedding_model,
                  entity_type, entity_id, source_message_id, expires_at)
                values (%s, %s, %s, %s, %s, %s, %s::{self.store.n.vector}, %s, %s, %s, %s, %s)""",
            mid, scope.organization_id, scope.user_id, memory_type if memory_type in TYPES else "note", content, h, vec(emb),
            self.provider.model if emb is not None else None, entity[0] if entity else None, entity[1] if entity else None,
            source_message_id, datetime.now(UTC) + timedelta(days=days) if days else None)
        return mid, "saved"

    async def update(self, scope: Scope, memory_id: str, content: str, memory_type: str | None = None, _emb: Any = None) -> bool:
        content = " ".join(content.split())[:300]
        if refuse(content):
            return False
        emb = _emb if _emb is not None else await self._embed(content)
        rows = await self.store._all(
            f"""update {self.t} set content = %s, content_hash = %s, embedding = %s::{self.store.n.vector}, embedding_model = %s,
                  memory_type = coalesce(%s, memory_type), updated_at = now()
                where id = %s and organization_id = %s and user_id = %s and deleted_at is null returning id""",
            content, content_hash(content.lower()), vec(emb), self.provider.model if emb is not None else None,
            memory_type if memory_type in TYPES else None, memory_id, scope.organization_id, scope.user_id)
        return bool(rows)

    async def forget(self, scope: Scope, memory_id: str) -> bool:
        rows = await self.store._all(
            f"""update {self.t} set deleted_at = now(), content = '(deleted)', embedding = null where id = %s and organization_id = %s
                and user_id = %s and deleted_at is null returning id""", memory_id, scope.organization_id, scope.user_id)
        return bool(rows)

    async def forget_all(self, scope: Scope) -> int:
        rows = await self.store._all(
            f"""update {self.t} set deleted_at = now(), content = '(deleted)', embedding = null where organization_id = %s and user_id = %s
                and deleted_at is null returning id""", scope.organization_id, scope.user_id)
        return len(rows)

    async def relevant(self, scope: Scope, query: str, k: int | None = None, embed: bool = True) -> list[dict]:
        """The person's memories closest to the question (or the most important and newest: without embeddings, or with
        embed=False for greetings and other short messages, which never pay for a query embedding)."""
        if not scope.memory:
            return []
        k = k or rag_settings().memory_top_k
        q = None
        if self.provider and embed and query.strip():
            try:
                q = (await self.provider.embed_query(query)).vectors[0]
            except EmbeddingError:
                q = None
        if q is None:
            return await self.store._all(
                f"select id, memory_type, content, created_at from {self.t} where organization_id = %s and user_id = %s and {self._live()} order by importance desc, updated_at desc limit %s",
                scope.organization_id, scope.user_id, k)
        return await self.store._all(
            f"""select id, memory_type, content, created_at, 1 - (embedding {self.store.n.cosine} %s::{self.store.n.vector}) as similarity
                from {self.t} where organization_id = %s and user_id = %s and {self._live()} and embedding is not null and embedding_model = %s
                order by embedding {self.store.n.cosine} %s::{self.store.n.vector} limit %s""",
            vec(q), scope.organization_id, scope.user_id, self.provider.model, vec(q), k)

    async def import_legacy(self, org: str) -> int:
        """Copies kohda.memories notes in (once; the same note twice is skipped). The old table is left as it is."""
        rows = await self.store._all("select id, user_id, note, created_at from kohda.memories order by created_at")
        n = 0
        for r in rows:
            scope = Scope(org, r["user_id"], "", "agent", False, False)
            _, what = await self.add(scope, r["note"], source_message_id=f"kohda.memories:{r['id']}")
            n += what == "saved"
        return n


# ---------------------------------------------------------------- conversation summaries


class Summaries:
    """The start of a long conversation, summarized once and reused (ai.conversation_summaries)."""

    def __init__(self, store: RagStore):
        self.store = store
        self.t = store.n.t("conversation_summaries")

    async def get(self, thread_id: str, org: str) -> dict | None:
        return await self.store._one(f"select * from {self.t} where thread_id = %s and organization_id = %s", thread_id, org)

    async def save(self, thread_id: str, scope: Scope, summary: str, covered: int, ids: list[str], model: str, tokens: tuple[int, int]) -> None:
        from psycopg.types.json import Jsonb

        await self.store._all(
            f"""insert into {self.t} (thread_id, organization_id, user_id, summary, covered_messages, source_message_ids, model, input_tokens, output_tokens)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                on conflict (thread_id) do update set summary = excluded.summary, covered_messages = excluded.covered_messages,
                  source_message_ids = excluded.source_message_ids, model = excluded.model, input_tokens = excluded.input_tokens,
                  output_tokens = excluded.output_tokens, updated_at = now()""",
            thread_id, scope.organization_id, scope.user_id, summary, covered, Jsonb(ids), model, tokens[0], tokens[1])

    async def delete(self, thread_id: str) -> None:
        await self.store._all(f"delete from {self.t} where thread_id = %s", thread_id)
