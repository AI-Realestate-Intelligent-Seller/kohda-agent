"""A chat end to end with a scripted model and a fake Hub: look up, propose, confirm, cancel, memory, streaming."""

from __future__ import annotations

import pytest
from fakes import AGENT, STAFF, Typist, ai, assert_valid_history, call, history, make
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.service import ChatService
from kohda.core.errors import KohdaError
from kohda.graph.builder import OKAY, build_graph
from kohda.storage.store import MemoryStore


async def test_lookup_flow(hub_calls):
    svc, model, store = make([
        ai(call("load_skill", {"name": "listings"}, "c1")),
        ai(call("api_read", {"path": "/listings?scope=mine"}, "c2")),
        ai(text="You have 1 active listing: 1 Main St."),
    ])
    view = await svc.ask(AGENT, "What are my active listings?", None)
    assert hub_calls == [("sam@spacematch.test", "GET", "/listings?scope=mine", None)]
    assert view["messages"][0] == {"role": "user", "text": "What are my active listings?", "at": view["messages"][0]["at"], "id": view["messages"][0]["id"]}
    answer = view["messages"][1]
    assert answer["text"] == "You have 1 active listing: 1 Main St."
    assert answer["steps"] == ["Checked Listings"]
    assert view["pending"] == []
    assert await store.questions_today(AGENT.id) == 1
    # the skill text reached the model, and the system prompt lists the skills
    second_call = model.seen[1]
    assert "Skills you can load" in second_call[0].content
    assert any(isinstance(m, ToolMessage) and "Launch checklist" in m.content for m in second_call)
    assert_valid_history(await history(svc, view["id"]))


async def test_action_waits_then_runs_on_confirm(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "profile"}, "c1")),
        ai(call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"bio": "I help Chicago families buy and sell homes."},
                               "summary": "Replace your profile bio with the new one."}, "c2")),
        ai(text="Done: your bio is updated."),
    ])
    view = await svc.ask(AGENT, "Write a professional bio and replace mine", None)
    assert hub_calls == []  # nothing changed yet
    assert len(view["pending"]) == 1
    card = view["pending"][0]
    assert card["label"] == "Profile & settings"
    assert card["summary"] == "Replace your profile bio with the new one."
    assert card["fields"] == [["Bio", "I help Chicago families buy and sell homes."]]

    view = await svc.confirm(AGENT, view["id"])
    assert hub_calls == [("sam@spacematch.test", "PATCH", "/users/me", {"bio": "I help Chicago families buy and sell homes."})]
    assert view["pending"] == []
    assert view["messages"][-1]["text"] == "Done: your bio is updated."
    assert "✓ Replace your profile bio with the new one." in view["messages"][-1]["steps"]
    assert store.actions[0]["status"] == "done"
    assert_valid_history(await history(svc, view["id"]))

    with pytest.raises(KohdaError) as error:  # a second tap does nothing
        await svc.confirm(AGENT, view["id"])
    assert error.value.status == 409


async def test_cancel_changes_nothing(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "profile"}, "c1"),
           call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"phone": "312 555 0100"}, "summary": "Change your phone to (312) 555-0100."}, "c2")),
        ai(text="Your phone is (312) 555-0100... wait, nothing changed."),
    ])
    view = await svc.ask(AGENT, "change my phone", None)
    assert len(view["pending"]) == 1
    view = await svc.cancel(AGENT, view["id"])
    assert hub_calls == []
    assert view["pending"] == []
    assert view["messages"][-1]["text"].endswith(OKAY)
    assert store.actions[0]["status"] == "cancelled"
    assert_valid_history(await history(svc, view["id"]))


async def test_asking_something_else_expires_the_change(hub_calls):
    svc, model, store = make([
        ai(call("load_skill", {"name": "profile"}, "c1"),
           call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"title": "Broker"}, "summary": "Change your title to Broker."}, "c2")),
        ai(text="It's Thursday."),
    ])
    view = await svc.ask(AGENT, "set my title to Broker", None)
    view = await svc.ask(AGENT, "actually, what day is it?", view["id"])
    assert hub_calls == []
    assert store.actions[0]["status"] == "expired"
    assert view["messages"][-1]["text"] == "It's Thursday."
    assert any("Not done: Change your title to Broker." in s for item in view["messages"] for s in item.get("steps", []))
    messages = await history(svc, view["id"])
    assert_valid_history(messages)
    assert any(isinstance(m, ToolMessage) and "asked something else" in m.content for m in messages)
    assert len(model.seen) == 2  # expiring didn't cost a model call


async def test_refusals(hub_calls):
    svc, model, store = make([
        ai(call("api_action", {"method": "PATCH", "path": "/users/me", "body": {"bio": "x" * 30}, "summary": "Change bio."}, "c1"),
           call("api_read", {"path": "/new-leads/board"}, "c2"),
           call("load_skill", {"name": "new-leads"}, "c3"),
           call("api_action", {"method": "POST", "path": "/users/me/delete-request", "summary": "Delete your account."}, "c4")),
        ai(text="I can't do those."),
    ])
    view = await svc.ask(AGENT, "do risky things", None)
    assert hub_calls == [] and store.actions == [] and view["pending"] == []
    results = {m.tool_call_id: m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage)}
    assert "Load the skill first: profile" in results["c1"].content and results["c1"].status == "error"
    assert "not in any skill" in results["c2"].content  # staff-only for an agent
    assert "No such skill" in results["c3"].content
    assert "not available" in results["c4"].content or "not in any skill" in results["c4"].content


async def test_staff_skill_and_failed_action(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "new-leads"}, "c1"),
           call("api_action", {"method": "POST", "path": "/new-leads/abc/call", "body": {"result": "No answer"}, "summary": "Log a no-answer call on Maria Lopez."}, "c2")),
        ai(text="The Hub didn't accept it: not found."),
    ])
    view = await svc.ask(STAFF, "log a no answer call on Maria", None)
    view = await svc.confirm(STAFF, view["id"])
    assert hub_calls[0][:3] == ("olive@spacematch.test", "POST", "/new-leads/abc/call")
    assert store.actions[0]["status"] == "failed"
    assert any(s.startswith("✗ Log a no-answer call") for s in view["messages"][-1]["steps"])


async def test_threads_are_private_and_deletable(hub_calls):
    svc, _, store = make([ai(text="Hi!")])
    view = await svc.ask(AGENT, "hello", None)
    with pytest.raises(KohdaError) as error:
        await svc.thread(STAFF, view["id"])
    assert error.value.status == 404
    assert [t["id"] for t in await svc.list_threads(AGENT)] == [view["id"]]
    await svc.delete(AGENT, view["id"], svc.graph.checkpointer)
    assert await svc.list_threads(AGENT) == []


async def test_private_skill_refused_in_shared_channel(hub_calls):
    """The database and Coding desk skills never work where others can read the answer (a Slack channel)."""
    from dataclasses import replace

    shared = replace(STAFF, channel="slack_channel")
    svc, _, store = make([
        ai(call("load_skill", {"name": "database"}, "c1"),
           call("api_action", {"method": "POST", "path": "/admin-db/query", "body": {"sql": "select 1"}, "summary": "Count listings."}, "c2")),
        ai(text="Ask me that in a direct message."),
    ])
    view = await svc.ask(shared, "how many listings are live?", None)
    results = {m.tool_call_id: m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage)}
    assert results["c1"].status == "error" and "direct message" in results["c1"].content
    assert results["c2"].status == "error" and hub_calls == [] and store.actions == []

    dm = replace(STAFF, channel="slack_dm")
    svc, _, store = make([
        ai(call("load_skill", {"name": "database"}, "d1")),
        ai(call("api_action", {"method": "POST", "path": "/admin-db/query", "body": {"sql": "select count(*) from listings"},
                               "summary": "Count the listings."}, "d2")),
        ai(text="There are 13."),
    ])
    await svc.ask(dm, "how many listings?", None)
    assert hub_calls == [("olive@spacematch.test", "POST", "/admin-db/query", {"sql": "select count(*) from listings"})]
    assert store.actions == []  # instant: no Confirm card for a read


async def test_memory_carries_across_chats(hub_calls):
    """remember saves a note; the next chat's question starts with it; forget removes it."""
    svc, model, store = make([
        ai(call("remember", {"note": "Prefers short answers with numbers first."}, "c1")),
        ai(text="Got it, I'll keep answers short."),
        ai(text="Sure."),
        ai(call("forget", {"note_id": "PLACEHOLDER"}, "c2")),
        ai(text="Forgotten."),
    ])
    first = await svc.ask(AGENT, "Always keep answers short", None)
    assert "Saved to memory" in first["messages"][-1]["steps"]
    note_id = store.memories[0]["id"]

    await svc.ask(AGENT, "What's new?", None)  # a new chat
    question = model.seen[2][-1]
    note = next(b["text"] for b in question.content if "your notes about this person" in b["text"])
    assert f"{note_id}: Prefers short answers" in note and "Always keep answers short" in note  # note + the earlier chat's title

    model.replies[0] = ai(call("forget", {"note_id": note_id}, "c2"))  # the id is only known now
    await svc.ask(AGENT, "Forget that", None)
    assert store.memories == []


async def test_no_notes_in_a_shared_channel(hub_calls):
    """Where others read the answer (a Slack channel), the person's notes are neither shown to the model nor saved."""
    from dataclasses import replace

    svc, model, store = make([ai(text="Sure.")])
    await store.add_note(AGENT.id, "Their client is Maria Lopez.")
    await svc.ask(replace(AGENT, channel="slack_channel"), "What's new?", None)
    assert not any("your notes about this person" in str(b) for b in model.seen[0][-1].content)

    svc, model, store = make([ai(call("remember", {"note": "Prefers short answers."}, "c1")), ai(text="Ask me in a DM.")])
    view = await svc.ask(replace(AGENT, channel="slack_channel"), "Always keep answers short", None)
    saved = next(m for m in await history(svc, view["id"]) if isinstance(m, ToolMessage) and m.tool_call_id == "c1")
    assert saved.status == "error" and "shared channel" in saved.content and store.memories == []


async def test_answers_stream_as_written(hub_calls):
    model = Typist(replies=[ai(call("load_skill", {"name": "listings"}, "c1"), text="Let me check."),
                            ai(call("api_read", {"path": "/listings"}, "c2")),
                            ai(text="You have 2 listings: 1 Main St and 2 Oak Ave.")], seen=[])
    svc = ChatService(build_graph(model, InMemorySaver()), MemoryStore())
    events: list[dict] = []
    view = await svc.ask(AGENT, "my listings?", None, None, events.append)
    words = [e["text"] for e in events if e["type"] == "text"]
    assert events[0] == {"type": "start", "threadId": view["id"]} and len(words) > 8
    assert "".join(words) == view["messages"][-1]["text"] == "Let me check.\n\nYou have 2 listings: 1 Main St and 2 Oak Ave."
    progress = [e["steps"] for e in events if e["type"] == "steps"]
    assert ["Checking Listings…"] in progress
    assert progress[-1] == view["messages"][-1]["steps"] == ["Checked Listings"]


async def test_knows_the_person_without_looking_up(hub_calls, hub_records):
    """Profile and own listings come with the first question, once, and again only after they change."""
    svc, model, _ = make([ai(text="475.1"), ai(text="One."), ai(text="Updated."), ai(text="Hi.")])

    def about_in(i: int) -> list[str]:
        return [b["text"] for b in model.seen[i][-1].content if b["text"].startswith("[What ")]

    view = await svc.ask(AGENT, "What's my license number?", None)
    [block] = about_in(0)
    assert "licenseNo: 475.1" in block and "id: L1; address: 1 Main St" in block
    assert "Other Rd" not in block and "999" not in block  # others' listings and unlisted fields stay out
    assert hub_calls == []  # no tool was needed

    await svc.ask(AGENT, "How many listings?", view["id"])
    assert about_in(1) == [] and len(hub_records["reads"]) == 2  # unchanged: not repeated, and not read again

    from kohda.chat.about import forget_about

    hub_records["/users/me"]["phone"] = "312-555-0199"
    forget_about(AGENT)
    await svc.ask(AGENT, "And now?", view["id"])
    assert "312-555-0199" in about_in(2)[0]

    hub_records.pop("/users/me"), hub_records.pop("/listings/pick")  # the Hub isn't answering: the chat still works
    assert (await svc.ask(STAFF, "hi", None))["messages"][-1]["text"] == "Hi."


async def test_chosen_languages_reach_the_instructions(hub_calls):
    """Languages chosen in the Hub end the system prompt; English only (the default) adds nothing."""
    from dataclasses import replace

    svc, model, _ = make([ai(text="Hola"), ai(text="Hi")])
    await svc.ask(replace(AGENT, languages=("es", "en")), "hola", None)
    rule = model.seen[0][0].content
    assert "# This person's languages" in rule and "Spanish (main), English" in rule and "Answer in Spanish by default" in rule
    assert "They didn't choose English" not in rule
    await svc.ask(AGENT, "hi", None)
    assert "# This person's languages" not in model.seen[1][0].content
