"""Stop, while an answer is being written: the words so far stay, the history stays valid, the chat goes on, and a
change the person confirmed is never cut off half-way."""

from __future__ import annotations

import asyncio

import pytest
from fakes import AGENT, STAFF, Typist, ai, assert_valid_history, call, history
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.service import ChatService
from kohda.core.errors import KohdaError
from kohda.graph.builder import build_graph
from kohda.storage.store import MemoryStore


class Slow(Typist):
    """Types a word, then lets everything else run."""

    async def _astream(self, *args, **kwargs):
        async for piece in super()._astream(*args, **kwargs):
            await asyncio.sleep(0.005)
            yield piece


def _chat(*replies):
    svc = ChatService(build_graph(Slow(replies=list(replies), seen=[]), InMemorySaver()), MemoryStore())
    events: list[dict] = []
    return svc, events


async def _until(events: list[dict], ok) -> dict:
    for _ in range(400):
        if hit := next((e for e in events if ok(e)), None):
            return hit
        await asyncio.sleep(0.005)
    raise AssertionError(f"never came: {events}")


async def test_stop_keeps_the_words_so_far(hub_calls):
    long = " ".join(f"word{i}" for i in range(300))
    svc, events = _chat(ai(text=long), ai(text="Sure, shorter."))
    asking = asyncio.create_task(svc.ask(AGENT, "tell me a lot", None, None, events.append))
    tid = (await _until(events, lambda e: e["type"] == "start"))["threadId"]
    await _until(events, lambda e: "rd3" in e.get("text", ""))
    with pytest.raises(KohdaError):
        await svc.stop(STAFF, tid)  # only their own chat
    assert await svc.stop(AGENT, tid) == {"stopping": True}
    view = await asyncio.wait_for(asking, 3)
    said = view["messages"][-1]["text"]
    assert said.startswith("word0 word1") and said.endswith("_Stopped._") and "word299" not in said
    assert await svc.stop(AGENT, tid) == {"stopping": False}  # nothing is running now
    view = await svc.ask(AGENT, "shorter please", tid, None, events.append)  # and the chat goes on
    assert view["messages"][-1]["text"] == "Sure, shorter."
    assert_valid_history(await history(svc, tid))


async def test_stop_at_once_keeps_the_question(hub_calls):
    svc, events = _chat(ai(text="Hello there."))

    def emit(event: dict) -> None:
        events.append(event)
        if event["type"] == "start":
            svc._stops[event["threadId"]].set()

    view = await svc.ask(AGENT, "hi", None, None, emit)
    assert [m["text"] for m in view["messages"]] == ["hi", "_Stopped._"]


async def test_stop_during_a_look_up(hub_calls, monkeypatch):
    from kohda.graph import builder

    looking, cut = asyncio.Event(), []

    async def slow(*args):
        looking.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cut.append(True)
            raise

    svc, events = _chat(ai(call("load_skill", {"name": "listings"}, "c1")), ai(call("api_read", {"path": "/listings"}, "c2")), ai(text="Next."))
    monkeypatch.setattr(builder.hub_api, "call", slow)
    asking = asyncio.create_task(svc.ask(AGENT, "my listings?", None, None, events.append))
    await asyncio.wait_for(looking.wait(), 3)
    tid = events[0]["threadId"]
    await svc.stop(AGENT, tid)
    view = await asyncio.wait_for(asking, 3)
    assert cut and view["messages"][-1]["text"] == "_Stopped._"
    assert_valid_history(await history(svc, tid))


CHANGE = {"method": "PATCH", "path": "/users/me", "body": {"bio": "New bio for my page."}, "summary": "Replace your bio."}


async def test_a_confirmed_change_finishes_first(hub_calls, monkeypatch):
    from kohda.graph import builder

    started, go, ran = asyncio.Event(), asyncio.Event(), []

    async def slow(caller, method, path, body=None):
        started.set()
        await go.wait()
        ran.append(path)
        return True, "{}"

    svc, events = _chat(ai(call("load_skill", {"name": "profile"}, "c0")),
                        ai(call("api_action", CHANGE, "c1"), call("api_action", {**CHANGE, "summary": "And once more."}, "c2")),
                        ai(text="Done: your bio is updated."))
    view = await svc.ask(AGENT, "new bio", None)
    monkeypatch.setattr(builder.hub_api, "call", slow)
    confirming = asyncio.create_task(svc.confirm(AGENT, view["id"], events.append))
    await asyncio.wait_for(started.wait(), 3)
    await svc.stop(AGENT, view["id"])
    await asyncio.sleep(0.05)
    assert not confirming.done()  # it waits for the change
    go.set()
    view = await asyncio.wait_for(confirming, 3)
    assert ran == ["/users/me"] and [a["status"] for a in svc.store.actions] == ["done", "cancelled"]  # the second never ran
    assert view["pending"] == [] and view["messages"][-1]["text"].endswith("_Stopped._")
    assert "✓ Replace your bio." in view["messages"][-1]["steps"]
    assert_valid_history(await history(svc, view["id"]))


async def test_stop_a_picture_being_made(hub_calls, monkeypatch):
    from kohda.attachments import image_maker
    from kohda.graph.state import Ctx

    started = asyncio.Event()

    async def slow(caller, body):
        started.set()
        await asyncio.sleep(30)

    svc, events = _chat(ai(call("make_image", {"prompt": "a lighthouse at dusk", "summary": "Make a lighthouse picture."}, "i1")),
                        ai(text="What else?"))
    plain = svc._ctx

    async def with_images(*args) -> Ctx:
        ctx = await plain(*args)
        ctx.images = True
        return ctx

    monkeypatch.setattr(svc, "_ctx", with_images)
    monkeypatch.setattr(image_maker, "run", slow)
    view = await svc.ask(AGENT, "draw a lighthouse", None)
    assert view["pending"]
    confirming = asyncio.create_task(svc.confirm(AGENT, view["id"], events.append))
    await asyncio.wait_for(started.wait(), 3)
    await svc.stop(AGENT, view["id"])
    view = await asyncio.wait_for(confirming, 3)
    assert view["pending"] == [] and svc.store.actions[0]["status"] == "cancelled"
    assert view["messages"][-1]["text"] == "_Stopped._"
    assert_valid_history(await history(svc, view["id"]))
    view = await svc.ask(AGENT, "never mind", view["id"])
    assert view["messages"][-1]["text"] == "What else?"
    assert_valid_history(await history(svc, view["id"]))
