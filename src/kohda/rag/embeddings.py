"""Embeddings: one interface, Voyage AI behind it (POST https://api.voyageai.com/v1/embeddings).

    embed_documents(texts)   input_type "document", in batches, a few at a time
    embed_query(text)        input_type "query", kept for a few minutes (the same question twice costs once)
    validate()               a configuration check that makes no request

Errors are sorted into retryable (429, 5xx, timeouts: exponential backoff with full jitter) and permanent (400, 401,
403: raised at once). Every vector's length is checked against RAG_EMBEDDING_DIMENSIONS, so a model change can never
put vectors of another size next to the old ones. The key is only ever sent in the Authorization header.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import random
import re
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx

from .config import VOYAGE_DIMENSIONS, VOYAGE_REQUEST_TOKENS, RagSettings, rag_settings

URL = "https://api.voyageai.com/v1/embeddings"
RERANK_URL = "https://api.voyageai.com/v1/rerank"
MAX_INPUTS = 1000  # Voyage's limit per request
LIMITS = re.compile(r"(\d+)\s*RPM and (\d+)K TPM", re.IGNORECASE)  # "...reduced rate limits of 3 RPM and 10K TPM"
log = logging.getLogger("kohda.rag")


class Pacer:
    """Keeps requests under Voyage's per-minute limits, so indexing doesn't hit 429 over and over. The limits come from
    RAG_EMBEDDING_REQUESTS_PER_MINUTE / RAG_EMBEDDING_TOKENS_PER_MINUTE, or are learned from Voyage's own 429 message
    (an account without a payment method: 3 requests and 10K tokens a minute). Background indexing waits its turn;
    a question being answered never waits (it uses keyword search instead)."""

    def __init__(self, rpm: int = 0, tpm: int = 0):
        self.rpm, self.tpm = rpm, tpm
        self._sent: deque[tuple[float, int]] = deque()  # (when, estimated tokens) in the last minute
        self._lock = asyncio.Lock()

    def learn(self, message: str) -> None:
        m = LIMITS.search(message or "")
        if m and (int(m.group(1)), int(m.group(2)) * 1000) != (self.rpm, self.tpm):
            self.rpm, self.tpm = int(m.group(1)), int(m.group(2)) * 1000
            log.warning("Voyage limits this account to %s requests and %s tokens a minute (no payment method on file): "
                        "indexing is paced to fit, searches use keywords when the minute's budget is spent.", self.rpm, self.tpm)

    def batch_tokens(self) -> int | None:
        """Largest batch that fits one minute's token budget (with room for the estimate being low)."""
        return int(self.tpm * 0.6) if self.tpm else None

    def _wait(self, tokens: int) -> float:
        now = time.monotonic()
        while self._sent and now - self._sent[0][0] >= 60:
            self._sent.popleft()
        waits = [0.0]
        if self.rpm and len(self._sent) >= self.rpm:
            waits.append(60 - (now - self._sent[len(self._sent) - self.rpm][0]))
        if self.tpm:
            used, budget = sum(t for _, t in self._sent), int(self.tpm * 0.8)
            if used + tokens > budget:
                freed = 0
                for when, t in self._sent:
                    freed += t
                    if used - freed + tokens <= budget:
                        waits.append(60 - (now - when))
                        break
                else:
                    waits.append(60 - (now - self._sent[-1][0]) if self._sent else 0.0)
        return max(waits)

    async def take(self, tokens: int, interactive: bool) -> None:
        if not (self.rpm or self.tpm):
            return
        async with self._lock:
            wait = self._wait(tokens)
            if wait > 0 and interactive:
                raise EmbeddingError("Voyage's per-minute limit is used up; using keyword search for now.", retryable=True)
            while wait > 0:
                await asyncio.sleep(wait + 0.5)
                wait = self._wait(tokens)
            self._sent.append((time.monotonic(), tokens))


class EmbeddingError(Exception):
    def __init__(self, message: str, retryable: bool, status: int | None = None):
        super().__init__(message)
        self.retryable, self.status = retryable, status


@dataclass
class Embedded:
    vectors: list[list[float]]
    tokens: int
    model: str
    dimensions: int


class Embedder(Protocol):
    model: str
    dimensions: int

    async def embed_documents(self, texts: list[str]) -> Embedded: ...
    async def embed_query(self, text: str) -> Embedded: ...


def estimate_tokens(text: str) -> int:
    """About 4 characters a token for English (no tokenizer download). Used for budgets and batching, not billing."""
    return max(1, math.ceil(len(text) / 4))


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def classify(status: int) -> bool:
    """Whether a Voyage HTTP status is worth retrying."""
    return status == 429 or status >= 500


class VoyageEmbedder:
    def __init__(self, settings: RagSettings | None = None, client: httpx.AsyncClient | None = None):
        s = settings or rag_settings()
        self.s = s
        self.model, self.dimensions = s.embedding_model, s.embedding_dimensions
        self._client = client
        self._gate = asyncio.Semaphore(s.embedding_concurrency)
        self._queries: OrderedDict[str, tuple[float, list[float]]] = OrderedDict()
        # Circuit breaker for questions being answered: after a rate limit or outage, query embeddings fail at once
        # (keyword search answers) until this time, instead of making the person wait for retries.
        self.cool_until = 0.0
        self.pacer = Pacer(s.embedding_requests_per_minute, s.embedding_tokens_per_minute)

    def validate(self) -> list[str]:
        problems = [p for p in self.s.problems() if "VOYAGE" in p or "EMBEDDING" in p or "dimension" in p]
        if self.model not in VOYAGE_DIMENSIONS:
            problems.append(f"Unknown Voyage model {self.model}.")
        return problems

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self.s.embedding_timeout_seconds, connect=10.0))
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(self, url: str, payload: dict, interactive: bool = False, tokens: int = 0) -> dict:
        """interactive: a person is waiting (a search). No retries: one try, and a rate limit or outage opens the
        breaker for a minute. Background indexing retries with backoff instead."""
        if not self.s.voyage_api_key:
            raise EmbeddingError("VOYAGE_API_KEY is not set.", retryable=False)
        if interactive and time.monotonic() < self.cool_until:
            raise EmbeddingError("Voyage is rate limited or unavailable; using keyword search for now.", retryable=True)
        attempt = 0
        while True:
            attempt += 1
            await self.pacer.take(tokens, interactive)
            try:
                async with self._gate:
                    res = await self.client().post(url, json=payload, headers={"Authorization": f"Bearer {self.s.voyage_api_key}"})
                if res.status_code < 400:
                    return res.json()
                retryable = classify(res.status_code)
                detail = ""
                try:
                    detail = str(res.json().get("detail") or "")[:200]
                except ValueError:
                    pass
                if res.status_code == 429:
                    self.pacer.learn(detail)
                error = EmbeddingError(f"Voyage answered {res.status_code}{': ' + detail if detail else ''}", retryable, res.status_code)
            except httpx.TimeoutException:
                error = EmbeddingError("Voyage took too long to answer.", retryable=True)
            except httpx.HTTPError as e:
                error = EmbeddingError(f"Couldn't reach Voyage ({e.__class__.__name__}).", retryable=True)
            if interactive and error.retryable:
                self.cool_until = time.monotonic() + 60
            if interactive or not error.retryable or attempt > self.s.embedding_max_retries:
                raise error
            # Full jitter: a random wait up to 2^attempt seconds (capped at 30 s), so parallel workers spread out.
            # A 429 waits at least 20 s (Voyage's reduced tier allows 3 requests a minute).
            floor = 20.0 if error.status == 429 else 0.0
            await asyncio.sleep(floor + random.uniform(0, min(30.0, 0.5 * 2 ** attempt)))

    def _check(self, vectors: list[list[float]], expected: int) -> None:
        if len(vectors) != expected:
            raise EmbeddingError(f"Voyage returned {len(vectors)} vectors for {expected} texts.", retryable=False)
        for v in vectors:
            if len(v) != self.dimensions:
                raise EmbeddingError(f"Voyage returned {len(v)} dimensions, expected {self.dimensions}.", retryable=False)

    async def _embed(self, texts: list[str], input_type: Literal["document", "query"]) -> Embedded:
        data = await self._request(URL, {"input": texts, "model": self.model, "input_type": input_type,
                                         "output_dimension": self.dimensions, "truncation": True}, interactive=input_type == "query",
                                   tokens=sum(estimate_tokens(t) for t in texts))
        rows = sorted(data.get("data") or [], key=lambda r: r.get("index", 0))
        vectors = [r["embedding"] for r in rows]
        self._check(vectors, len(texts))
        return Embedded(vectors, int((data.get("usage") or {}).get("total_tokens") or 0), self.model, self.dimensions)

    def batches(self, texts: list[str]) -> list[list[int]]:
        """Indexes of texts per request: at most RAG_EMBEDDING_BATCH_SIZE texts and half the model's token limit."""
        cap = VOYAGE_REQUEST_TOKENS.get(self.model, 320_000) // 2
        if self.pacer.batch_tokens():
            cap = min(cap, self.pacer.batch_tokens())
        out: list[list[int]] = []
        current: list[int] = []
        tokens = 0
        for i, t in enumerate(texts):
            n = estimate_tokens(t)
            if current and (len(current) >= min(self.s.embedding_batch_size, MAX_INPUTS) or tokens + n > cap):
                out.append(current)
                current, tokens = [], 0
            current.append(i)
            tokens += n
        if current:
            out.append(current)
        return out

    async def embed_documents(self, texts: list[str]) -> Embedded:
        if not texts:
            return Embedded([], 0, self.model, self.dimensions)
        groups = self.batches(texts)
        results = await asyncio.gather(*(self._embed([texts[i] for i in g], "document") for g in groups))
        vectors: list[list[float]] = [[] for _ in texts]
        for g, r in zip(groups, results, strict=True):
            for i, v in zip(g, r.vectors, strict=True):
                vectors[i] = v
        return Embedded(vectors, sum(r.tokens for r in results), self.model, self.dimensions)

    async def embed_document(self, text: str) -> Embedded:
        return await self.embed_documents([text])

    async def embed_query(self, text: str) -> Embedded:
        key = content_hash(f"{self.model}:{self.dimensions}:{text}")
        hit = self._queries.get(key)
        if hit and time.monotonic() - hit[0] < 600:
            self._queries.move_to_end(key)
            return Embedded([hit[1]], 0, self.model, self.dimensions)
        out = await self._embed([text], "query")
        self._queries[key] = (time.monotonic(), out.vectors[0])
        while len(self._queries) > 500:
            self._queries.popitem(last=False)
        return out

    async def rerank(self, query: str, documents: list[str], top_k: int) -> tuple[list[tuple[int, float]], int]:
        """[(index into documents, relevance score)] best first, and the tokens billed."""
        data = await self._request(RERANK_URL, {"query": query, "documents": documents, "model": self.s.rerank_model_name,
                                                "top_k": top_k, "truncation": True}, interactive=True,
                                   tokens=estimate_tokens(query) * len(documents) + sum(estimate_tokens(d) for d in documents))
        return [(int(r["index"]), float(r["relevance_score"])) for r in data.get("data") or []], int((data.get("usage") or {}).get("total_tokens") or 0)


class HashEmbedder:
    """Deterministic stand-in for tests: words hashed into a fixed-size vector, so texts sharing words are close.
    Never used outside tests (no setting selects it)."""

    def __init__(self, dimensions: int = 1024, model: str = "test-hash"):
        self.model, self.dimensions = model, dimensions
        self.calls: list[tuple[str, int]] = []

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dimensions
        for word in text.lower().split():
            w = "".join(ch for ch in word if ch.isalnum())
            if len(w) > 2:
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dimensions] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    async def embed_documents(self, texts: list[str]) -> Embedded:
        self.calls.append(("document", len(texts)))
        return Embedded([self._vec(t) for t in texts], sum(estimate_tokens(t) for t in texts), self.model, self.dimensions)

    async def embed_document(self, text: str) -> Embedded:
        return await self.embed_documents([text])

    async def embed_query(self, text: str) -> Embedded:
        self.calls.append(("query", 1))
        return Embedded([self._vec(text)], estimate_tokens(text), self.model, self.dimensions)


_default: VoyageEmbedder | None = None


def embedder() -> VoyageEmbedder | None:
    """The configured provider, or None when there's no key (keyword search only)."""
    global _default
    s = rag_settings()
    if not s.voyage_api_key:
        return None
    if _default is None:
        _default = VoyageEmbedder(s)
    return _default
