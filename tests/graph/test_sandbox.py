"""The sandbox (code execution) and audio: the tool and its switch, files handed to the person and deleted later,
what the history keeps, and songs or speech made after Confirm."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fakes import AGENT, ai, call, rules, tool, tooled
from langchain_core.messages import AIMessage, HumanMessage

from kohda.graph import builder, sandbox
from kohda.graph.web import for_model
from kohda.hub import client as hub_api

SOON = (datetime.now(UTC) + timedelta(minutes=50)).isoformat()


def coded(*files: str, text: str = "Here you go.", container: str = "cont_1") -> AIMessage:
    """A reply that ran code in the sandbox and wrote these files."""
    return AIMessage(content=[
        {"type": "server_tool_use", "id": "srv_1", "name": "bash_code_execution", "input": {"command": "python make.py"}},
        {"type": "bash_code_execution_tool_result", "tool_use_id": "srv_1", "content": {
            "type": "bash_code_execution_result", "stdout": "ok", "stderr": "", "return_code": 0,
            "content": [{"type": "bash_code_execution_output", "file_id": f} for f in files]}},
        {"type": "text", "text": text},
    ], response_metadata={"stop_reason": "end_turn", "container": {"id": container, "expires_at": SOON}})


FILES = {"file_png": ("chart.png", "image/png", b"\x89PNG..."), "file_csv": ("prices.csv", "text/csv", b"a,b\n1,2\n"),
         "file_big": ("huge.zip", "application/zip", b"x")}


@pytest.fixture
def sandbox_world(monkeypatch):
    saved: list[dict] = []
    deleted: list[tuple] = []

    class Files:
        async def retrieve_metadata(self, fid):
            name, mime, data = FILES[fid]
            return SimpleNamespace(filename=name, mime_type=mime, size_bytes=9 * 1024**2 if fid == "file_big" else len(data))

        async def download(self, fid):
            data = FILES[fid][2]

            class Body:
                async def read(self):
                    return data
            return Body()

    async def post_json(caller, path, body, timeout=60.0):
        saved.append({"path": path, **body})
        return {"id": f"up:{body['name'].replace('.', '-')}-0123456789", "name": body["name"], "mimeType": body["mimeType"], "size": 8}

    monkeypatch.setattr(sandbox, "anthropic_client", lambda: SimpleNamespace(files=Files()))
    monkeypatch.setattr(hub_api, "post_json", post_json)
    monkeypatch.setattr(builder, "delete_after", lambda ids, expires: deleted.append((ids, expires)))
    return saved, deleted


async def test_sandbox_files_are_handed_over_and_deleted_later(hub_calls, sandbox_world):
    saved, deleted = sandbox_world
    svc, model, store = tooled([coded("file_png", "file_csv", "file_big"), ai(text="Sure.")])
    await store.save_rules(rules(webSearch=False, webFetch=False, sandbox=True), "Olive")
    view = await svc.ask(AGENT, "chart these prices and give me a CSV", None)
    reply = view["messages"][-1]
    assert tool(model.given[0], "code_execution") == {"type": "code_execution_20260521", "name": "code_execution"}
    assert "private sandbox" in model.seen[0][0].content and "{sandbox}" not in model.seen[0][0].content
    assert [s["path"] for s in saved] == ["/assistant/files", "/assistant/files"]  # the 9 MB one isn't sent
    assert saved[1]["mimeType"] == "text/csv" and saved[1]["data"] == "YSxiCjEsMgo="
    assert reply["images"] == [{"id": "up:chart-png-0123456789", "name": "chart.png", "mimeType": "image/png"}]
    assert reply["files"] == [{"id": "up:prices-csv-0123456789", "name": "prices.csv", "mimeType": "text/csv"}]
    assert "Ran code in the sandbox" in reply["steps"]
    assert "Couldn't hand over huge.zip (too big (8 MB max))" in reply["steps"]
    assert deleted and deleted[0][0] == ["file_png", "file_csv", "file_big"]
    # The next question goes to the same container, with the code's blocks kept.
    await svc.ask(AGENT, "thanks", view["id"])
    assert model.containers[1] == "cont_1"
    assert "bash_code_execution_tool_result" in str(model.seen[1])


async def test_sandbox_off_means_no_tool_and_no_code_in_the_history(hub_calls, sandbox_world):
    svc, model, store = tooled([coded("file_csv"), ai(text="ok")])
    await store.save_rules(rules(webSearch=False, webFetch=False, sandbox=True), "Olive")
    view = await svc.ask(AGENT, "make a csv", None)
    await store.save_rules(rules(webSearch=False, webFetch=False, sandbox=False), "Olive")
    await svc.ask(AGENT, "again?", view["id"])
    assert tool(model.given[1], "code_execution") is None
    assert "private sandbox" not in model.seen[1][0].content
    assert "server_tool_use" not in str(model.seen[1]) and "Here you go." in str(model.seen[1])
    assert model.containers[1] is None


def test_web_off_sandbox_on_keeps_code_and_drops_search():
    question = HumanMessage(content="q")
    mixed = AIMessage(content=[
        {"type": "server_tool_use", "id": "w1", "name": "web_search", "input": {"query": "x"}},
        {"type": "web_search_tool_result", "tool_use_id": "w1", "content": []},
        {"type": "server_tool_use", "id": "c1", "name": "bash_code_execution", "input": {"command": "ls"}},
        {"type": "bash_code_execution_tool_result", "tool_use_id": "c1", "content": {"type": "bash_code_execution_result", "stdout": ""}},
        {"type": "text", "text": "done", "citations": [{"url": "u"}]},
    ])
    sent = for_model([question, mixed, HumanMessage(content="next")], web=False, old_web=True, code=True)[1].content
    assert [b["type"] for b in sent] == ["server_tool_use", "bash_code_execution_tool_result", "text"]
    assert "citations" not in sent[-1]
    # Both off: only the words.
    assert [b["type"] for b in for_model([question, mixed], web=False, old_web=True, code=False)[1].content] == ["text"]


def test_file_ids_only_from_code_results():
    message = coded("file_a", "file_b", "file_a")
    assert sandbox.file_ids(message) == ["file_a", "file_b"]
    assert sandbox.file_ids(AIMessage(content=[{"type": "text", "text": "file_id file_x"}])) == []
    assert sandbox.ran_sandbox(message) and not sandbox.ran_sandbox(AIMessage(content="hi"))


async def test_song_is_made_after_confirm_and_shown_with_a_player(monkeypatch, hub_calls):
    made = {"id": "up:song-0123456789", "name": "chicago-nights.mp3", "mimeType": "audio/mpeg", "size": 9000, "audio": True, "mode": "sing"}

    async def fake(caller, method, path, body=None):
        hub_calls.append((caller.email, method, path, body))
        return True, json.dumps(made)

    monkeypatch.setattr(hub_api, "call", fake)
    body = {"mode": "sing", "text": "[Verse]\nLights on the lake", "style": "upbeat Punjabi pop, male vocals", "seconds": 60}
    svc, _model, store = tooled([
        ai(call("load_skill", {"name": "audio"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/assistant/audio", "body": body,
                               "summary": "Sing 'Chicago Nights' (60 s, upbeat Punjabi pop)"}, "c2"), text="Here are the lyrics…"),
        ai(text="Here's your song."),
    ])
    await store.save_rules(rules(webSearch=False), "Olive")
    view = await svc.ask(AGENT, "write me a song about Chicago and sing it", None)
    assert view["pending"] and view["pending"][0]["label"] == "Audio"
    assert not any(p == "/assistant/audio" for *_, p, _ in [(c[0], c[1], c[2], c[3]) for c in hub_calls])  # nothing made yet
    view = await svc.confirm(AGENT, view["id"])
    assert ("sam@spacematch.test", "POST", "/assistant/audio", body) in hub_calls
    assert view["messages"][-1]["files"] == [{"id": "up:song-0123456789", "name": "chicago-nights.mp3", "mimeType": "audio/mpeg"}]
