"""What is sent to Claude: requests only grow at the end, older thinking is dropped, stable ids."""

from __future__ import annotations

import json

from fakes import AGENT, ai, call, make
from langchain_core.messages import HumanMessage


def test_fill_ids_is_stable():
    from kohda.graph.tools import fill_ids

    a = fill_ids({"x": "$new_uuid", "y": ["$new_uuid"]}, "call-1")
    assert a == fill_ids({"x": "$new_uuid", "y": ["$new_uuid"]}, "call-1")
    assert a["x"] != a["y"][0] and a != fill_ids({"x": "$new_uuid", "y": ["$new_uuid"]}, "call-2")


def test_claude_drops_thinking_from_older_instructions():
    """Chats saved before a prompt or skill change must keep working instead of failing with a 400."""
    from kohda.main import make_model

    payload = make_model()._get_request_payload([HumanMessage("hi")])
    assert payload["thinking"] == {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    assert "thinking-binding-controls-2026-08-01" in payload["betas"]


async def test_requests_only_append(hub_calls, hub_records):
    """Each request to Claude starts with exactly the one before it, so its thinking stays valid (and cached)."""
    from kohda.chat.about import forget_about
    from kohda.main import make_model

    change = {"method": "PATCH", "path": "/users/me", "body": {"phone": "1"}, "summary": "Change your phone number."}
    svc, model, _ = make([
        ai(call("load_skill", {"name": "profile"}, "c1")), ai(call("api_action", change, "c2")), ai(text="Changed."),
        ai(call("api_action", change, "c3")), ai(call("api_action", change, "c4")),
        ai(call("show_buttons", {"buttons": [{"label": "Yes", "reply": "Yes"}]}, "c5"), text="Pick one"), ai(text="Done."),
    ])
    view = await svc.ask(AGENT, "change my phone", None)
    await svc.confirm(AGENT, view["id"])
    hub_records["/users/me"]["phone"] = "1"
    forget_about(AGENT)
    await svc.ask(AGENT, "again", view["id"])
    await svc.cancel(AGENT, view["id"])
    await svc.ask(AGENT, "once more", view["id"])
    await svc.ask(AGENT, "something else", view["id"])  # the waiting change expires
    await svc.ask(AGENT, "Yes", view["id"])

    claude = make_model()

    def blocks(messages: list) -> list[str]:  # as sent: turns split into their blocks (same-role turns are merged)
        sent = claude._get_request_payload(messages)
        return [json.dumps(sent["system"])] + [
            json.dumps([m["role"], b]) for m in sent["messages"]
            for b in (m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}])]

    assert len(model.seen) == 7
    for before, after in zip(model.seen, model.seen[1:]):
        assert blocks(after)[: len(blocks(before))] == blocks(before)
