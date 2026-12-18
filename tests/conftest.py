"""Shared test setup. Settings come from the environment, so these are set before any Kohda module is imported.
Fixtures: hub_records (autouse: what the Hub has on the person) and hub_calls (a fake Hub API, recording each call)."""

from __future__ import annotations

import os

os.environ["KOHDA_ANTHROPIC_API_KEY"] = "test-not-a-key"
os.environ["KOHDA_SERVICE_KEY"] = "svc-test"
os.environ["KOHDA_DATABASE_URL"] = ""

import json

import pytest

from kohda.hub import client as hub_api


@pytest.fixture(autouse=True)
def hub_records(monkeypatch):
    """What the Hub has on the person (chat/about.py). Tests never call a real Hub."""
    from kohda.chat import about

    records = {"/users/me": {"name": "Sam Agent", "phone": "312-555-0100", "licenseNo": "475.1", "bio": None},
               "/listings/pick": [{"id": "L1", "address": "1 Main St", "status": "Active", "agentEmail": "Sam@spacematch.test", "sellerPhone": "999"},
                                  {"id": "L2", "address": "9 Other Rd", "status": "Active", "agentEmail": "else@spacematch.test"}]}
    reads: list[str] = []

    async def get_json(caller, path, timeout=5.0):
        reads.append(path)
        return records.get(path)

    monkeypatch.setattr(hub_api, "get_json", get_json)
    about._kept.clear()
    records["reads"] = reads
    return records


@pytest.fixture
def hub_calls(monkeypatch):
    made: list[tuple] = []

    async def fake(caller, method, path, body=None):
        made.append((caller.email, method, path, body))
        if path.startswith("/listings"):
            return True, json.dumps([{"address": "1 Main St", "status": "Active"}, {"address": "2 Oak Ave", "status": "Closed"}])
        if path == "/users/me" and method == "GET":
            return True, json.dumps({"name": "Sam Agent", "bio": "old bio"})
        if path.endswith("/share") and method == "POST":
            return True, json.dumps({"url": "https://hub.example/f/seller-intake?link=x", "prefilled": ["fullName"]})
        if path == "/coding/plans" and method == "POST":
            return True, json.dumps({"sessionId": "sesn_0123456789", "file": "plan-1797253050.md"})
        if path == "/users/me" and method == "PATCH":
            return True, json.dumps({"ok": True})
        return False, "The Hub refused this (404): Not found"

    monkeypatch.setattr(hub_api, "call", fake)
    return made
