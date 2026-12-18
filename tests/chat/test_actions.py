"""Changes that run at once or after Confirm, ids filled in, buttons, and Coding desk plans followed live."""

from __future__ import annotations

import re

from fakes import AGENT, STAFF, ai, call, history, make
from langchain_core.messages import ToolMessage


async def test_reel_order_from_attached_clips(hub_calls):
    """Attached files reach the model as ids; "$new_uuid" becomes one stable UUID; the order runs only on Confirm."""
    order = {"requestId": "$new_uuid", "tier": "quick",
             "options": {"purpose": "just_listed", "style": "trending", "palette": "black_gold"},
             "clips": [{"id": "up:clip1", "role": "talk"}]}
    svc, model, store = make([
        ai(call("load_skill", {"name": "reels"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/reel-studio/orders", "body": order,
                               "summary": "Order a free Short Reel (Just listed) from tour.mp4."}, "c2")),
        ai(text="Your Reel is in the editing queue."),
    ])
    files = [{"id": "up:clip1", "name": "tour.mp4", "mimeType": "video/mp4", "size": 45_000_000}]
    view = await svc.ask(AGENT, "Make a just listed reel from this", None, files)
    assert view["messages"][0]["files"] == [{"name": "tour.mp4", "mimeType": "video/mp4"}]
    first = model.seen[0][-1]
    assert any("tour.mp4 (video, 45.0 MB): id up:clip1" in b["text"] for b in first.content)
    card = view["pending"][0]
    assert card["label"] == "Reel Studio"
    assert ["Options › Style", "trending"] in card["fields"]
    assert not any(k == "Request id" for k, _ in card["fields"])  # generated ids stay off the card

    await svc.confirm(AGENT, view["id"])
    sent = hub_calls[0][3]
    assert hub_calls[0][1:3] == ("POST", "/reel-studio/orders")
    assert re.fullmatch(r"[0-9a-f-]{36}", sent["requestId"]) and sent["clips"] == order["clips"]
    assert sent["requestId"] == store.actions[0]["body"]["requestId"]  # the same id the log shows


async def test_form_link_runs_at_once_with_buttons(hub_calls):
    """Making a form link is 'instant' (no Confirm card); show_buttons reaches the chat bubble; bad buttons are refused."""
    url = "https://hub.example/f/seller-intake?link=x"
    svc, model, store = make([
        ai(call("load_skill", {"name": "forms"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/forms/seller-intake/share",
                               "body": {"answers": {"fullName": "Maria Lopez"}},
                               "summary": "Make a Seller Intake link for Maria Lopez."}, "c2")),
        ai(call("show_buttons", {"buttons": [{"label": "Bad", "copy": "a", "open": "/x"}]}, "c3")),
        ai(call("show_buttons", {"buttons": [{"label": "Copy link", "copy": url},
                                             {"label": "Email it", "email": "Hi Maria", "subject": "SpaceMatch"}]}, "c4"),
           text="Here's Maria's link."),
        ai(text=""),
    ])
    view = await svc.ask(AGENT, "Send Seller Intake to Maria Lopez", None)
    assert view["pending"] == [] and store.actions == []
    assert hub_calls[0][1:4] == ("POST", "/forms/seller-intake/share", {"answers": {"fullName": "Maria Lopez"}})
    reply = view["messages"][-1]
    assert "✓ Make a Seller Intake link for Maria Lopez." in reply["steps"]
    assert reply["buttons"] == [{"label": "Copy link", "kind": "copy", "value": url},
                                {"label": "Email it", "kind": "email", "value": "Hi Maria", "subject": "SpaceMatch"}]
    assert any(isinstance(m, ToolMessage) and m.tool_call_id == "c3" and m.status == "error" for m in await history(svc, view["id"]))


async def test_coding_desk_approve_waits_for_confirm_and_preview_links_stay_out(hub_calls):
    """Approving puts code live: always a Confirm card. Signed preview links are never made in a chat."""
    svc, model, store = make([
        ai(call("load_skill", {"name": "coding-desk"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/coding/tasks/t1/preview-link", "body": {}, "summary": "Make a preview link."}, "c2"),
           call("api_action", {"method": "POST", "path": "/coding/tasks/t1/approve",
                               "body": {"heads": {"frontend": "abc"}},
                               "summary": "Approve task #12 Agent filter: it goes live on the real Hub in a few minutes."}, "c3")),
        ai(text="Approved. It goes live in a few minutes."),
    ])
    view = await svc.ask(STAFF, "Approve task 12", None)
    assert hub_calls == []
    assert [p["summary"] for p in view["pending"]] == ["Approve task #12 Agent filter: it goes live on the real Hub in a few minutes."]

    view = await svc.confirm(STAFF, view["id"])
    assert hub_calls == [("olive@spacematch.test", "POST", "/coding/tasks/t1/approve", {"heads": {"frontend": "abc"}})]
    refused = next(m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage) and m.tool_call_id == "c2")
    assert refused.status == "error" and "not available" in str(refused.content)


async def test_started_plan_is_followed_live_in_the_chat(hub_calls):
    """A plan started from the chat comes back as a `coding` item: the app shows its progress and the plan by itself."""
    svc, _, _ = make([
        ai(call("load_skill", {"name": "coding-desk"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/coding/plans",
                               "body": {"title": "Status tabs on Listings", "details": "Tabs ALL, ACTIVE, PENDING on My listings."},
                               "summary": "Ask the AI coder to plan: Status tabs on Listings."}, "c2")),
        ai(text="Planning has started. Its progress shows below."),
    ])
    view = await svc.ask(STAFF, "Add status tabs on the listings page", None)
    assert view["messages"][-1].get("coding") is None  # nothing started before Confirm
    view = await svc.confirm(STAFF, view["id"])
    assert view["messages"][-1]["coding"] == [{"kind": "plan", "session": "sesn_0123456789", "file": "plan-1797253050.md", "title": "Status tabs on Listings"}]


async def test_buttons_alone_are_not_an_answer(hub_calls):
    """show_buttons with no words yet: the buttons stay and the model goes on once to write the answer above them."""
    svc, model, store = make([
        ai(call("show_buttons", {"buttons": [{"label": "Open the desk", "open": "/admin-panel/coding"}]}, "c1")),
        ai(text="No open coding tasks right now."),
    ])
    view = await svc.ask(AGENT, "How many coding tasks are open?", None)
    reply = view["messages"][-1]
    assert reply["text"] == "No open coding tasks right now."
    assert reply["buttons"] == [{"label": "Open the desk", "kind": "open", "value": "/admin-panel/coding"}]
    nudge = next(m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage) and m.tool_call_id == "c1")
    assert nudge.status != "error" and "no words yet" in str(nudge.content)
