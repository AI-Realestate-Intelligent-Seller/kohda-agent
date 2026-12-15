"""RAG settings (RAG_* and VOYAGE_API_KEY), read from the environment or kohda/.env like Kohda's own KOHDA_* settings.

Everything is off by default: with RAG_ENABLED=false Kohda behaves exactly as before. Each optional part (memory,
technical index, auto indexing, reranking, summaries) has its own switch so it can be turned on alone.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..config import HOME

# Voyage models and the dimensions they can return (docs.voyageai.com/docs/embeddings, checked 2026-12-15).
VOYAGE_DIMENSIONS: dict[str, tuple[int, ...]] = {
    "voyage-4-large": (256, 512, 1024, 2048),
    "voyage-4": (256, 512, 1024, 2048),
    "voyage-4-lite": (256, 512, 1024, 2048),
    "voyage-code-4": (256, 512, 1024, 2048),
    "voyage-3-large": (256, 512, 1024, 2048),
    "voyage-3.5": (256, 512, 1024, 2048),
    "voyage-3.5-lite": (256, 512, 1024, 2048),
    "voyage-code-3": (256, 512, 1024, 2048),
}
# Tokens per request the Voyage API accepts, per model (voyage-4: 320K). Batches stay well under it.
VOYAGE_REQUEST_TOKENS = {"voyage-4-lite": 1_000_000, "voyage-3.5-lite": 1_000_000, "voyage-4-large": 120_000,
                         "voyage-3-large": 120_000, "voyage-code-3": 120_000}
# USD per million tokens (docs.voyageai.com/docs/pricing; the first 200M are free per account for the 4 series).
VOYAGE_PRICES = {"voyage-4-large": 0.12, "voyage-4": 0.06, "voyage-4-lite": 0.02, "voyage-code-4": 0.12,
                 "rerank-2.5": 0.05, "rerank-2.5-lite": 0.02, "rerank-3": 0.05, "rerank-3-lite": 0.02}
DEFAULT_RERANK_MODEL = "rerank-2.5"
SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class RagSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_", env_file=HOME / ".env", extra="ignore")

    enabled: bool = False
    voyage_api_key: str = Field(default="", validation_alias=AliasChoices("VOYAGE_API_KEY", "RAG_VOYAGE_API_KEY"), repr=False)

    embedding_provider: Literal["voyage"] = "voyage"
    embedding_model: str = "voyage-4"
    embedding_dimensions: int = 1024
    embedding_batch_size: int = Field(default=32, ge=1, le=1000)
    embedding_concurrency: int = Field(default=2, ge=1, le=16)
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)
    embedding_max_retries: int = Field(default=5, ge=0, le=10)
    # Voyage's per-minute limits for this account (0 = unknown: learned from Voyage's 429 message if it sends one).
    embedding_requests_per_minute: int = Field(default=0, ge=0)
    embedding_tokens_per_minute: int = Field(default=0, ge=0)

    vector_store: Literal["pgvector"] = "pgvector"
    database_schema: str = "ai"
    # The organization every row belongs to. The Hub is one brokerage today; the column is there so a second one can't
    # read the first one's knowledge (every query filters on it).
    organization_id: str = "spacematch"

    chunk_size: int = Field(default=600, ge=100, le=4000)  # tokens
    chunk_overlap: int = Field(default=80, ge=0, le=1000)

    search_mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    vector_top_k: int = Field(default=20, ge=1, le=200)
    keyword_top_k: int = Field(default=20, ge=1, le=200)
    final_top_k: int = Field(default=8, ge=1, le=50)
    max_context_tokens: int = Field(default=6000, ge=200, le=60_000)
    # Cosine similarity a chunk found only by meaning needs to be kept (0 to 1). Tuned with `kohda-rag eval`.
    min_similarity: float = Field(default=0.35, ge=0, le=1)
    max_chunks_per_document: int = Field(default=3, ge=1, le=20)
    rrf_k: int = Field(default=60, ge=1)

    rerank_enabled: bool = False
    rerank_model: str = ""

    auto_index_enabled: bool = False
    sync_interval_minutes: int = Field(default=30, ge=1, le=24 * 60)

    memory_enabled: bool = False
    memory_top_k: int = Field(default=5, ge=1, le=50)
    memory_retention_days: int = Field(default=0, ge=0)  # 0 = memories don't expire unless given an expiry

    technical_index_enabled: bool = False
    # Repository paths (relative to the folder that holds kohda/, backend/ and frontend/) that may be indexed as
    # technical knowledge. Comma separated. Secrets, .env files, dependencies and builds are always excluded.
    technical_paths: str = "kohda/README.md,kohda/src/kohda,backend/src/modules,backend/src/config,backend/README.md,backend/CMA_BUILDER.md,backend/foundation.md,frontend/src/admin/routes.js,frontend/src/admin/navigation.js"
    # Application documentation (Markdown) to index for everyone, same base folder. Comma separated.
    docs_paths: str = ""

    max_retrieval_iterations: int = Field(default=3, ge=1, le=10)
    retrieval_timeout_ms: int = Field(default=5000, ge=200, le=60_000)
    # Look things up before the model answers, for questions that look like they need knowledge (never for greetings
    # or for current numbers, which come from the live app).
    auto_retrieve: bool = True
    # "full": AGENT.md is sent whole, as before. "lean": its sections listed under rag_sections leave the prompt and are
    # found by search instead. Switch back to full at any time.
    prompt_mode: Literal["full", "lean"] = "full"
    # Summarize the start of long conversations instead of sending all of it each time.
    summaries_enabled: bool = False
    summary_trigger_tokens: int = Field(default=40_000, ge=2000)
    summary_keep_turns: int = Field(default=6, ge=1, le=50)
    summary_model: str = "claude-haiku-5-5"

    log_retrieval: bool = True
    track_usage: bool = True
    debug: bool = False

    @property
    def schema(self) -> str:
        return self.database_schema

    @property
    def rerank_model_name(self) -> str:
        return self.rerank_model or DEFAULT_RERANK_MODEL

    def problems(self) -> list[str]:
        """What's wrong with the configuration (empty when RAG can run). Never includes a secret's value."""
        out = []
        if not SCHEMA_NAME.match(self.database_schema):
            out.append("RAG_DATABASE_SCHEMA must be a plain lower-case identifier.")
        if self.chunk_overlap >= self.chunk_size:
            out.append("RAG_CHUNK_OVERLAP must be smaller than RAG_CHUNK_SIZE.")
        dims = VOYAGE_DIMENSIONS.get(self.embedding_model)
        if dims is None:
            out.append(f"RAG_EMBEDDING_MODEL {self.embedding_model!r} isn't a known Voyage model ({', '.join(VOYAGE_DIMENSIONS)}).")
        elif self.embedding_dimensions not in dims:
            out.append(f"{self.embedding_model} returns {', '.join(map(str, dims))} dimensions, not {self.embedding_dimensions}.")
        if self.embedding_dimensions > 2000:
            out.append("pgvector's HNSW index takes at most 2000 dimensions (vector type); use 1024.")
        if not self.voyage_api_key:
            out.append("VOYAGE_API_KEY is not set: only keyword search works and nothing new can be embedded.")
        return out


# Set when a RAG_* value can't be read (e.g. RAG_ENABLED=tru): RAG stays off and says why, Kohda still starts.
invalid: str | None = None


@lru_cache
def rag_settings() -> RagSettings:
    global invalid
    try:
        invalid = None
        return RagSettings()
    except ValidationError as error:
        # Names only: the bad values are left out of the message (one of them could be a key).
        fields = ", ".join(sorted({"RAG_" + str(e["loc"][0]).upper() for e in error.errors() if e.get("loc")}))
        invalid = f"invalid value for {fields} in kohda/.env (use true/false, numbers, or the documented choices)"
        logging.getLogger("kohda.rag").error("RAG off: %s", invalid)
        return RagSettings.model_construct(enabled=False)


def is_on() -> bool:
    return rag_settings().enabled
