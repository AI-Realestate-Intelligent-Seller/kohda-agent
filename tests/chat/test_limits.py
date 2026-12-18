"""Daily and per-chat limits, and saved settings beating the environment."""

from __future__ import annotations

import pytest
from fakes import AGENT, ai, make, rules

from kohda.core.errors import KohdaError


async def test_daily_limit(hub_calls, monkeypatch):
    from kohda.core import config

    svc, _, store = make([ai(text="one")])
    monkeypatch.setattr(config.settings(), "daily_limit", 1)
    await svc.ask(AGENT, "first", None)
    with pytest.raises(KohdaError) as error:
        await svc.ask(AGENT, "second", None)
    assert error.value.status == 429


async def test_zero_means_no_limit(hub_calls, monkeypatch):
    from kohda.core import config

    svc, _, _ = make([ai(text="one"), ai(text="two")])
    monkeypatch.setattr(config.settings(), "daily_limit", 0)
    monkeypatch.setattr(config.settings(), "max_questions", 0)
    first = await svc.ask(AGENT, "first", None)
    again = await svc.ask(AGENT, "second", first["id"])
    assert again["messages"][-1]["text"] == "two"


async def test_saved_limits_win_over_the_environment(hub_calls):
    svc, _, store = make([ai(text=str(i)) for i in range(6)])
    await store.save_rules(rules(limitsOn=True, messagesPerDay=4, chatsPerDay=2, messagesPerChat=2), "Olive")
    first = await svc.ask(AGENT, "one", None)
    await svc.ask(AGENT, "two", first["id"])
    with pytest.raises(KohdaError) as full:
        await svc.ask(AGENT, "three", first["id"])
    assert full.value.code == "thread_full"
    second = await svc.ask(AGENT, "new chat", None)
    await svc.delete(AGENT, second["id"], svc.graph.checkpointer)  # deleting one doesn't give it back
    with pytest.raises(KohdaError) as chats:
        await svc.ask(AGENT, "another chat", None)
    assert (chats.value.status, chats.value.code) == (429, "chat_limit")
    assert (await svc.status(AGENT))["dailyLimit"] == 4
    await store.save_rules(rules(limitsOn=False, messagesPerDay=1, chatsPerDay=1), "Olive")  # switched off: numbers don't count
    assert (await svc.ask(AGENT, "another chat", None))["messages"][-1]["text"]
    assert (await svc.status(AGENT))["dailyLimit"] == 0
