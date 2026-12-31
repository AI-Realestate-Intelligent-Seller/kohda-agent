"""A question can be any length. Only the model has a limit, and reaching it never breaks the chat."""

from __future__ import annotations

import anthropic
import httpx
import pytest
from fakes import AGENT, Script, ai, assert_valid_history, call, history, make
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.service import ChatService
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.graph.builder import WRAP_UP, build_graph
from kohda.storage.store import MemoryStore

LONG = "All of this counts. " * 20_000 + "THE END"


async def test_the_whole_text_reaches_the_model(hub_calls):
    svc, model, _ = make([ai(text="Read it.")])
    view = await svc.ask(AGENT, LONG, None)
    assert model.seen[-1][-1].content[-1]["text"] == LONG
    assert view["messages"][0]["text"] == LONG and len(view["title"]) < 200


async def test_more_than_the_model_can_read_leaves_the_chat_working(hub_calls):
    class Small(Script):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if any("THE END" in str(m.content) for m in messages):
                raise anthropic.BadRequestError("prompt is too long: 1200000 tokens > 1000000 maximum", body=None,
                                                response=httpx.Response(400, request=httpx.Request("POST", "https://x.test")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    svc = ChatService(build_graph(Small(replies=[ai(text="Hello."), ai(text="Still here.")], seen=[]), InMemorySaver()), MemoryStore())
    chat = await svc.ask(AGENT, "Hi", None)
    with pytest.raises(KohdaError) as failed:
        await svc.ask(AGENT, LONG, chat["id"])
    assert failed.value.code == "too_long" and "Send it in parts" in failed.value.message
    assert [m.type for m in await history(svc, chat["id"])] == ["human", "ai"]  # the long one is out again
    after = await svc.ask(AGENT, "And now?", chat["id"])
    assert after["messages"][-1]["text"] == "Still here."


def _look(i: int):
    return ai(call("load_skill", {"name": f"nothing-{i}"}, f"c{i}"))


async def test_many_steps_are_fine(hub_calls):
    svc, model, _ = make([*(_look(i) for i in range(40)), ai(text="All 40 done.")])
    view = await svc.ask(AGENT, "Forty things, please", None)
    assert view["messages"][-1]["text"] == "All 40 done." and len(model.seen) == 41


async def test_at_the_last_step_it_answers_with_what_it_has(hub_calls, monkeypatch):
    monkeypatch.setattr(settings(), "max_steps", 4)

    class Busy(Script):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if kwargs.get("tool_choice") != {"type": "none"}:
                self.replies.insert(0, _look(len(self.seen)))
            return super()._generate(messages, stop, run_manager, **kwargs)

    model = Busy(replies=[ai(text="Here's what I have. Write \"continue\" for the rest."), ai(text="And the rest.")], seen=[])
    svc = ChatService(build_graph(model, InMemorySaver()), MemoryStore())
    view = await svc.ask(AGENT, "A very long list of things", None)
    assert view["messages"][-1]["text"].startswith("Here's what I have.") and len(model.seen) == 4
    assert model.seen[-1][-1].content == WRAP_UP
    saved = await history(svc, view["id"])
    assert_valid_history(saved)
    assert not any(m.content == WRAP_UP for m in saved)
    assert "And the rest." in (await svc.ask(AGENT, "continue", view["id"]))["messages"][-1]["text"]
