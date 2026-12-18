"""Reading the code on GitHub: admins only, only the listed repositories, never secrets, and it works in a chat."""

from __future__ import annotations

import base64
import dataclasses
import json
from typing import Any

import httpx
import pytest
from fakes import AGENT, Script, ai, call
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.service import ChatService
from kohda.code import github
from kohda.core.config import settings
from kohda.graph.builder import build_graph
from kohda.storage.store import MemoryStore

ADMIN = dataclasses.replace(AGENT, id="u9", name="Ada Admin", role="admin")
ENV_FILE = "KOHDA_SERVICE_KEY=abc"
ROUTES = (
    "import { Router } from 'express';\n"
    "const token = 'sk-ant-api03-supersecretvalue1234567890';\n"
    "export const listingRoutes = Router();\n"
    + "".join(f"// line {i}\n" for i in range(4, 1001))
)
TREE = [{"path": p, "type": "blob", "size": 10} for p in
        ("src/modules/listings/listing.routes.ts", "src/modules/listings/listing.service.ts", ".env", "node_modules/x/index.js", "README.md")]


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


@pytest.fixture
def gh(monkeypatch):
    """A fake GitHub API that records each request."""
    monkeypatch.setenv("KOHDA_GITHUB_TOKEN", "github_pat_test_only")
    settings.cache_clear()
    github._trees.clear()
    seen: list[str] = []
    search = {"status": 200}

    def handle(request: httpx.Request) -> httpx.Response:
        url = request.url
        seen.append(url.path + ("?" + url.query.decode() if url.query else ""))
        assert request.headers["authorization"] == "Bearer github_pat_test_only"
        if url.path.endswith("/git/trees/main"):
            return httpx.Response(200, json={"tree": TREE})
        if url.path == "/search/code":
            if search["status"] != 200:
                return httpx.Response(search["status"], json={"message": "nope"})
            return httpx.Response(200, json={"items": [
                {"path": "src/modules/listings/listing.routes.ts", "repository": {"full_name": "AI-Realestate-Intelligent-Seller/hub-spacematch-backend"},
                 "text_matches": [{"fragment": "export const listingRoutes = Router();"}]},
                {"path": ".env", "repository": {"full_name": "AI-Realestate-Intelligent-Seller/hub-spacematch-backend"}, "text_matches": []},
            ]})
        if "/contents/" in url.path:
            path = url.path.split("/contents/", 1)[1]
            if path == "src/modules/listings/listing.routes.ts":
                return httpx.Response(200, json={"type": "file", "size": len(ROUTES), "encoding": "base64", "content": b64(ROUTES)})
            if path == ".env":
                return httpx.Response(200, json={"type": "file", "size": 20, "encoding": "base64", "content": b64(ENV_FILE)})
            return httpx.Response(404, json={})
        return httpx.Response(404, json={})

    fake = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(github, "client", lambda: fake)
    yield {"seen": seen, "search": search}
    settings.cache_clear()


async def test_only_admins_in_any_channel(gh):
    assert github.allowed(ADMIN)
    text, bad = await github.run_tool(AGENT, "code_read", {"repo": "backend", "path": "README.md"})
    assert bad and "admins only" in text
    assert gh["seen"] == []  # refused before GitHub
    shared = dataclasses.replace(ADMIN, channel="slack_channel")  # an admin in a shared Slack channel: allowed
    text, bad = await github.run_tool(shared, "code_search", {"query": "listing", "repo": "backend"})
    assert not bad and "listing.routes.ts" in text
    agent_shared = dataclasses.replace(AGENT, channel="slack_channel")
    assert (await github.run_tool(agent_shared, "code_list", {"repo": "backend"}))[1]


def test_off_without_a_token(monkeypatch):
    monkeypatch.setenv("KOHDA_GITHUB_TOKEN", "")
    settings.cache_clear()
    try:
        assert not github.enabled() and not github.allowed(ADMIN)
    finally:
        settings.cache_clear()


async def test_read_numbers_lines_removes_credentials_and_pages(gh):
    text, bad = await github.run_tool(ADMIN, "code_read", {"repo": "backend", "path": "src/modules/listings/listing.routes.ts"})
    assert not bad
    assert "backend:src/modules/listings/listing.routes.ts (branch main), lines 1-400 of 1001" in text
    assert "    1  import { Router } from 'express';" in text
    assert "sk-ant-" not in text and "(line removed: it looked like a credential)" in text
    assert "code_read with start_line 401" in text
    more, _ = await github.run_tool(ADMIN, "code_read", {"repo": "backend", "path": "src/modules/listings/listing.routes.ts", "start_line": 1000})
    assert "lines 1000-1001 of 1001" in more and "more below" not in more


async def test_secrets_unknown_repos_and_climbing_are_refused(gh):
    for args in ({"repo": "backend", "path": ".env"}, {"repo": "backend", "path": "node_modules/x/index.js"}):
        text, bad = await github.run_tool(ADMIN, "code_read", args)
        assert bad and "never shown" in text
    text, bad = await github.run_tool(ADMIN, "code_read", {"repo": "someone-else", "path": "a.py"})
    assert bad and "Unknown repository" in text
    text, bad = await github.run_tool(ADMIN, "code_read", {"repo": "backend", "path": "../../etc/passwd"})
    assert bad and ".." in text
    assert not any("/contents/" in s for s in gh["seen"])  # none of these reached GitHub


async def test_search_finds_contents_and_file_names_but_never_secret_files(gh):
    text, bad = await github.run_tool(ADMIN, "code_search", {"query": "listing", "repo": "backend"})
    assert not bad
    assert "- backend: src/modules/listings/listing.routes.ts\n    … export const listingRoutes = Router();" in text
    assert "listing.service.ts" in text  # from the file names
    assert ".env" not in text
    q = next(s for s in gh["seen"] if s.startswith("/search/code"))
    assert "repo%3AAI-Realestate-Intelligent-Seller%2Fhub-spacematch-backend" in q


async def test_search_falls_back_to_file_names(gh):
    gh["search"]["status"] = 422
    text, bad = await github.run_tool(ADMIN, "code_search", {"query": "listing service", "repo": "backend"})
    assert not bad and "Code search didn't work" in text and "listing.service.ts" in text


async def test_list_a_folder(gh):
    text, _ = await github.run_tool(ADMIN, "code_list", {"repo": "backend", "path": "src/modules"})
    assert text.splitlines() == ["backend:src/modules", "listings/"]
    top, _ = await github.run_tool(ADMIN, "code_list", {"repo": "backend"})
    assert "README.md (10 bytes)" in top and ".env" not in top and "node_modules/" not in top


class Recorder(Script):
    tools_seen: list[Any] = []

    def bind_tools(self, tools, **kwargs):
        self.tools_seen.append([t["name"] for t in tools])
        return self


async def test_in_a_chat_admins_get_the_tools_and_answers_come_from_the_code(gh):
    store = MemoryStore()
    model = Recorder(replies=[ai(call("code_read", {"repo": "backend", "path": "src/modules/listings/listing.routes.ts"}, "c1")),
                              ai(text="The listing routes are in listing.routes.ts.")], seen=[], tools_seen=[])
    svc = ChatService(build_graph(model, InMemorySaver()), store)
    out = await svc.ask(ADMIN, "Where are the listing routes?", None)
    assert "code_read" in model.tools_seen[0]
    assert out["messages"][-1]["steps"] == ["Read listing.routes.ts"]
    sent = json.dumps([str(m.content) for m in model.seen[-1]])
    assert "lines 1-400 of 1001" in sent and "# Reading the code" in str(model.seen[0][0].content)

    plain = Recorder(replies=[ai(text="Hi.")], seen=[], tools_seen=[])
    svc2 = ChatService(build_graph(plain, InMemorySaver()), store)
    await svc2.ask(AGENT, "hello", None)
    assert "code_read" not in plain.tools_seen[0] and "# Reading the code" not in str(plain.seen[0][0].content)
