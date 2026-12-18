"""Which questions search Hub knowledge, identifiers, settings validation and secret redaction."""

from __future__ import annotations

import pytest

from kohda.rag.config import RagSettings
from kohda.rag.ingestion.sources import excluded, redact
from kohda.rag.retrieval import identifiers, needs_knowledge


@pytest.mark.parametrize("text,expected", [
    ("hi", False), ("Thanks!", False), ("ok kohda", False), ("good morning", False),
    ("How many active listings do I have?", False), ("Show me my listings", False),
    ("How do I request a CMA?", True), ("How are comparable properties selected?", True),
    ("Summarize the seller's latest feedback", True), ("Explain the seller dashboard", True),
    # general questions: answered naturally, no Hub search
    ("How can I convert a PDF to JPEG?", False), ("What is the capital of Australia?", False),
    ("How do I write a polite email to decline a meeting?", False), ("Why is the sky blue?", False),
    ("Explain compound interest simply", False),
    # Hub questions phrased the same way still search
    ("How can I change my headshot?", True), ("How do I send a seller intake form?", True),
    ("What did buyers say at the showing for 12 Oak St?", True), ("What is the history of MLS 11223344?", True),
])
def test_auto_retrieval_routing(text, expected):
    assert needs_knowledge(text) is expected


def test_identifiers_found():
    ids = identifiers('Compare MLS 11223344 at 12 Oak St with GET /listings/{id}/cma in cmaReports and listing_plans.ts "Price a home"')
    assert "11223344" in ids and any("Oak St" in i for i in ids) and any(i.startswith("GET /listings") for i in ids)
    assert "cmaReports" in ids and "Price a home" in ids


def test_config_validation():
    s = RagSettings(_env_file=None, embedding_model="voyage-4", embedding_dimensions=1000, chunk_size=200, chunk_overlap=300, voyage_api_key="")
    problems = " ".join(s.problems())
    assert "1024" in problems and "OVERLAP" in problems and "VOYAGE_API_KEY" in problems
    assert "secret" not in repr(RagSettings(_env_file=None, voyage_api_key="secret"))


def test_secrets_never_indexed():
    text, n = redact("ok\napi_key = 'abcd1234efgh5678'\nkey=sk-ant-abcdefghijklmnop\nfine")
    assert n == 2 and "abcd1234" not in text and "sk-ant" not in text
    assert excluded("backend/.env") and excluded("kohda/.env.example") and excluded("frontend/node_modules/x/index.js")
    assert excluded("backend/dist/server.js") and not excluded("backend/src/modules/cma/cma.service.ts")
