"""Voyage: batching, input types, dimensions, retries and free-tier pacing (mocked at the HTTP layer)."""

from __future__ import annotations

import json

import httpx
import pytest
from rag_support import voyage

from kohda.rag.config import RagSettings
from kohda.rag.embeddings import EmbeddingError, VoyageEmbedder


async def test_voyage_batches_and_input_types(monkeypatch):
    seen = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen.append(body)
        assert req.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0.1] * 1024} for i in range(len(body["input"]))],
                                         "usage": {"total_tokens": 7 * len(body["input"])}})

    v = voyage(handler)
    out = await v.embed_documents(["a", "b", "c"])
    assert len(out.vectors) == 3 and out.tokens == 21
    assert [len(b["input"]) for b in seen] == [2, 1]  # RAG_EMBEDDING_BATCH_SIZE=2
    assert all(b["input_type"] == "document" and b["output_dimension"] == 1024 and b["model"] == "voyage-4" for b in seen)
    q = await v.embed_query("what is a cma")
    assert seen[-1]["input_type"] == "query" and q.tokens == 7
    again = await v.embed_query("what is a cma")  # cached: no new request, no new tokens
    assert again.tokens == 0 and len(seen) == 3


async def test_voyage_rejects_wrong_dimensions():
    v = voyage(lambda req: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 512}], "usage": {"total_tokens": 1}}))
    with pytest.raises(EmbeddingError, match="512"):
        await v.embed_documents(["a"])


async def test_voyage_retries_rate_limits_not_auth(monkeypatch):
    waits = []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("kohda.rag.embeddings.random.uniform", lambda a, b: 0.0)
    monkeypatch.setattr("kohda.rag.embeddings.asyncio.sleep", no_sleep)  # no real waiting between retries
    calls = {"n": 0}

    def flaky(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"detail": "slow down"})
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0] * 1024}], "usage": {"total_tokens": 1}})

    assert len((await voyage(flaky).embed_documents(["x"])).vectors) == 1 and calls["n"] == 2
    assert waits == [20.0]  # a 429 waits at least 20 s before the retry (Voyage's reduced tier: 3 requests a minute)
    calls["n"] = 0

    def denied(req):
        calls["n"] += 1
        return httpx.Response(401, json={"detail": "bad key"})

    with pytest.raises(EmbeddingError) as e:
        await voyage(denied).embed_documents(["x"])
    assert not e.value.retryable and calls["n"] == 1 and "test-key" not in str(e.value)


async def test_voyage_free_tier_is_learned_and_paced(monkeypatch):
    """After Voyage's "3 RPM and 10K TPM" 429, indexing waits its turn instead of hitting 429 again; batches fit the
    token budget; a question doesn't wait (keyword search answers it)."""
    clock = {"t": 1000.0}
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)
        clock["t"] += seconds

    monkeypatch.setattr("kohda.rag.embeddings.time.monotonic", lambda: clock["t"])
    monkeypatch.setattr("kohda.rag.embeddings.asyncio.sleep", fake_sleep)
    monkeypatch.setattr("kohda.rag.embeddings.random.uniform", lambda a, b: 0.0)
    calls = []

    def handler(req):
        body = json.loads(req.content)
        calls.append(clock["t"])
        if len(calls) == 1:
            return httpx.Response(429, json={"detail": "You have not yet added your payment method in the billing page and will "
                                                       "have reduced rate limits of 3 RPM and 10K TPM."})
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0.1] * 1024} for i in range(len(body["input"]))],
                                         "usage": {"total_tokens": 1}})

    s = RagSettings(_env_file=None, voyage_api_key="test-key", embedding_batch_size=1000, embedding_max_retries=3)
    v = VoyageEmbedder(s, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await v.embed_documents(["x"])
    assert (v.pacer.rpm, v.pacer.tpm) == (3, 10_000)
    texts = ["word " * 1000] * 12  # ~1,250 tokens each, 15K in all: more than one minute's budget
    assert all(sum(len(texts[i]) // 4 for i in g) <= 6000 for g in v.batches(texts))
    await v.embed_documents(texts)
    later = calls[1:]
    for i in range(3, len(later)):  # never more than 3 requests in any 60 seconds
        assert later[i] - later[i - 3] >= 60
    v.pacer._sent.extend([(clock["t"], 1)] * 3)  # this minute's 3 requests are spent: a question doesn't wait for them
    before = len(waits)
    with pytest.raises(EmbeddingError, match="keyword search"):
        await v.embed_query("how do I request a CMA")
    assert len(waits) == before
