"""Editing a sent message, bookmarks, archive, download, and what a share link shows."""

from __future__ import annotations

import zipfile

import anthropic
import httpx
import pytest
from fakes import AGENT, Script, ai, assert_valid_history, call, history, make
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.context import attached_to
from kohda.chat.keep import _free, file_name, shared_message, snippet
from kohda.chat.service import ChatService
from kohda.core.errors import KohdaError
from kohda.graph.builder import build_graph
from kohda.storage import uploads
from kohda.storage.store import MemoryStore


class Files:
    async def read(self, caller, upload_id, purpose, max_bytes):
        return (b"%PDF-1.4 plan", "application/pdf") if upload_id.startswith("up:plan") else None

    async def save(self, *a):
        return None


@pytest.fixture
def files():
    uploads.use(Files())
    yield
    uploads.use(uploads.HubUploads())


async def test_an_edited_message_replaces_what_came_after_it(hub_calls):
    svc, model, store = make([ai(text="One."), ai(text="Two."), ai(text="Three."), ai(text="Two again.")])
    chat = await svc.ask(AGENT, "First", None)
    await svc.ask(AGENT, "Second", chat["id"])
    chat = await svc.ask(AGENT, "Third", chat["id"])
    second = chat["messages"][2]
    assert second["text"] == "Second" and chat["messages"][3]["id"] == second["id"]
    for m in (chat["messages"][0], second):
        await svc.mark(AGENT, chat["id"], m["id"], True)
    after = await svc.ask(AGENT, "Second, better", chat["id"], edit_id=second["id"])
    assert [m["text"] for m in after["messages"]] == ["First", "One.", "Second, better", "Two again."]
    assert not any("Third" in str(m.content) for m in model.seen[-1])
    assert_valid_history(await history(svc, chat["id"]))
    assert after["title"] == "First" and [b["text"] for b in await svc.marked_answers(AGENT)] == ["One."]
    model.replies.append(ai(text="Fresh."))
    renamed = await svc.ask(AGENT, "A new start", chat["id"], edit_id=after["messages"][0]["id"])
    assert renamed["title"] == "A new start" and len(renamed["messages"]) == 2 and await svc.marked_answers(AGENT) == []


async def test_editing_drops_a_change_waiting_for_confirm(hub_calls):
    svc, _, store = make([
        ai(call("load_skill", {"name": "reels"}, "c1")),
        ai(call("api_action", {"method": "POST", "path": "/reel-studio/orders", "summary": "Order a Reel.", "body": {
            "requestId": "$new_uuid", "tier": "quick", "options": {"purpose": "just_listed", "style": "trending", "palette": "black_gold"},
            "clips": [{"id": "up:clip1", "role": "talk"}]}}, "c2")),
        ai(text="All right."), ai(text="Still here."),
    ])
    chat = await svc.ask(AGENT, "Order a Reel", None, [{"id": "up:clip1", "name": "tour.mp4", "mimeType": "video/mp4", "size": 45_000_000}])
    assert len(chat["pending"]) == 1
    after = await svc.ask(AGENT, "Never mind", chat["id"], edit_id=chat["messages"][0]["id"])
    assert after["pending"] == [] and [m["text"] for m in after["messages"]] == ["Never mind", "All right."]
    assert hub_calls == [] and [a["status"] for a in store.actions] == ["expired"]
    assert_valid_history(await history(svc, chat["id"]))
    assert (await svc.ask(AGENT, "And?", chat["id"]))["messages"][-1]["text"] == "Still here."


async def test_an_edit_that_is_too_long_changes_nothing(hub_calls):
    class Small(Script):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if any("HUGE" in str(m.content) for m in messages):
                raise anthropic.BadRequestError("prompt is too long: 2 tokens > 1 maximum", body=None,
                                                response=httpx.Response(400, request=httpx.Request("POST", "https://x.test")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    svc = ChatService(build_graph(Small(replies=[ai(text="Hello."), ai(text="Still fine.")], seen=[]), InMemorySaver()), MemoryStore())
    chat = await svc.ask(AGENT, "Hi", None)
    with pytest.raises(KohdaError, match="parts"):
        await svc.ask(AGENT, "HUGE", chat["id"], edit_id=chat["messages"][0]["id"])
    same = await svc.thread(AGENT, chat["id"])
    assert [m["text"] for m in same["messages"]] == ["Hi", "Hello."] and same["title"] == "Hi"
    assert (await svc.ask(AGENT, "And?", chat["id"]))["messages"][-1]["text"] == "Still fine."


async def test_an_edit_keeps_the_files_and_needs_a_real_message(hub_calls, files):
    svc, model, _ = make([ai(text="Read."), ai(text="Read again.")])
    plan = {"id": "up:plan-0001", "name": "Plan (v2).pdf", "mimeType": "application/pdf"}
    chat = await svc.ask(AGENT, "Read this", None, [plan])
    after = await svc.ask(AGENT, "Read it slowly", chat["id"], edit_id=chat["messages"][0]["id"])
    [question] = [m for m in await history(svc, chat["id"]) if m.type == "human"]
    assert attached_to(question) == [{"name": plan["name"], "mimeType": plan["mimeType"], "id": plan["id"]}]
    assert after["messages"][0]["files"][0]["name"] == plan["name"]
    with pytest.raises(KohdaError) as gone:
        await svc.ask(AGENT, "x", chat["id"], edit_id=chat["messages"][0]["id"])  # already replaced
    assert gone.value.status == 404
    with pytest.raises(KohdaError):
        await svc.ask(AGENT, "x", None, edit_id="q1")


async def test_bookmark_and_archive(hub_calls):
    svc, _, store = make([ai(text="A."), ai(text="B."), ai(text="Back.")])
    one, two = (await svc.ask(AGENT, "One", None))["id"], (await svc.ask(AGENT, "Two", None))["id"]
    assert (await svc.keep(AGENT, one, True, None))["bookmarked"]
    assert (await svc.keep(AGENT, two, None, True))["archived"]
    assert [(t["id"], t["bookmarked"]) for t in await svc.list_threads(AGENT)] == [(one, True)]
    assert [t["id"] for t in await svc.list_threads(AGENT, archived=True)] == [two]
    await svc.ask(AGENT, "More", two)  # writing in it brings it back
    assert {t["id"] for t in await svc.list_threads(AGENT)} == {one, two}
    for _ in range(35):  # a bookmarked chat stays in the list however old it is
        await store.create_thread(AGENT, "newer")
    listed = await svc.list_threads(AGENT)
    assert len(listed) == 31 and one in {t["id"] for t in listed}
    other = type(AGENT)(id="someone-else", name="X", email="x@x.test", role="agent")
    with pytest.raises(KohdaError):
        await svc.keep(other, one, False, None)


async def test_the_download_has_the_words_and_the_files(hub_calls, files):
    svc, _, _ = make([ai(text="**Hello** اردو")])
    up = [{"id": f"up:plan-000{i}", "name": "plan.pdf", "mimeType": "application/pdf"} for i in (1, 2)]
    lost = {"id": "up:lost-0001", "name": "../../lost.txt", "mimeType": "text/plain"}
    chat = await svc.ask(AGENT, "What: is/this?", None, [*up, lost])
    # Hub mode shows no id for a document, so say them as standalone Kohda does
    view = await svc.thread(AGENT, chat["id"])
    view["messages"][0]["files"] = [*up, lost]

    async def thread(*a):
        return view

    svc.thread = thread
    path, name, done = await svc.download(AGENT, chat["id"])
    assert name == "What is this.zip"
    with zipfile.ZipFile(path) as pack:
        assert sorted(pack.namelist()) == ["What is this/chat.txt", "What is this/files/plan (2).pdf", "What is this/files/plan.pdf"]
        text = pack.read("What is this/chat.txt").decode("utf-8-sig")
    assert "What: is/this?" in text and "اردو" in text and "files/plan (2).pdf" in text and "lost.txt (not included)" in text
    await done()
    from pathlib import Path

    assert not Path(path).exists()


def test_names_and_snippets():
    assert file_name("../..\\a:b?.pdf") == "a b .pdf" and file_name("...") == "file"
    taken = {""}
    assert [_free("A.txt", taken), _free("a.txt", taken), _free("a", taken)] == ["A.txt", "a (2).txt", "a"]
    assert snippet("## Hi\n**you**, [see](https://x.test)") == "Hi you , see"


def test_a_shared_copy_leaves_private_parts_out():
    seen = shared_message({"role": "assistant", "text": "Done.", "at": "x", "id": "q1", "steps": ["Read an email"],
                           "buttons": [{"value": "/connections/gmail/start?x"}], "codingTasks": [3],
                           "images": [{"id": "up:1", "name": "a.png", "mimeType": "image/png"}]})
    assert set(seen) == {"role", "text", "sources", "images", "files"}
    assert shared_message({"role": "user", "text": "Hi", "files": [{"id": "up:9", "name": "p.pdf", "mimeType": "x/y"}]})["files"] == [
        {"name": "p.pdf", "mimeType": "x/y"}]
    assert shared_message({"role": "assistant", "text": "", "steps": ["x"]}) is None
