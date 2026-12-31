"""A question can be any length. Only the model has a limit, and reaching it never breaks the chat."""

from __future__ import annotations

import anthropic
import httpx
import pytest
from fakes import AGENT, Script, ai, history, make
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.service import ChatService
from kohda.core.errors import KohdaError
from kohda.graph.builder import build_graph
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
