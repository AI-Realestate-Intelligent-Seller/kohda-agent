"""Web search and web fetch: limits, site lists, refusals, the filtering container and what the chat shows."""

from __future__ import annotations

from fakes import (
    AGENT,
    Tooled,
    ai,
    assert_valid_history,
    cited,
    rules,
    searched,
    tool,
    tooled,
)
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from kohda.chat.admin import AdminService
from kohda.chat.service import ChatService
from kohda.graph.builder import build_graph
from kohda.storage.store import MemoryStore


async def test_web_search_answer_sources_and_count(hub_calls):
    words = [{"type": "text", "text": "Rates are "}, cited("about 6.1%"), {"type": "text", "text": " this week"},
             cited(", a bit lower", "https://other.example/b"), {"type": "text", "text": "."}]
    svc, model, store = tooled([searched("s1", stop="pause_turn"), searched("s2", words=words)])
    view = await svc.ask(AGENT, "what are mortgage rates?", None)
    reply = view["messages"][-1]
    assert reply["text"] == "Rates are about 6.1% this week, a bit lower."  # paused, went on by itself
    assert reply["steps"] == ["Searched the web"]
    assert [s["url"] for s in reply["sources"]] == ["https://rates.example/a", "https://other.example/b"]
    assert tool(model.given[0], "web_search") == {"type": "web_search_20260318", "name": "web_search", "max_uses": 3, "user_location": {
        "type": "approximate", "city": "Chicago", "region": "Illinois", "country": "US", "timezone": "America/Chicago"}}
    assert tool(model.given[0], "web_fetch") == {
        "type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 3, "max_content_tokens": 25_000,
        "citations": {"enabled": True}, "url_sources": {"client_tool_results": {"type": "none"}}}
    assert "You can search the web" in model.seen[0][0].content and "can't search the web" not in model.seen[0][0].content
    usage = await AdminService(svc.store).usage(1)
    assert usage["totals"]["searches"] == 2 and usage["people"][0]["cost"] > 0.02


async def test_web_search_off_and_daily_cap(hub_calls):
    svc, model, store = tooled([searched("s1", "s2", words=[cited("Six percent.")]), ai(text="ok"), ai(text="ok"), ai(text="ok")])
    await store.save_rules(rules(searchesPerDay=3), "Olive")
    view = await svc.ask(AGENT, "rates?", None)
    await svc.ask(AGENT, "and now?", view["id"])
    assert tool(model.given[1], "web_search")["max_uses"] == 1  # what is left of the day's 3
    assert "web_search_tool_result" in str(model.seen[1])
    await store.save_rules(rules(webSearch=False, webFetch=False), "Olive")
    await svc.ask(AGENT, "and now?", view["id"])
    assert all(t["name"] != "web_search" for t in model.given[2])
    sent = model.seen[2]
    assert "can't search the web" in sent[0].content and "{" + "web}" not in sent[0].content and "{no web}" not in sent[0].content
    assert "Six percent." in str(sent) and "server_tool_use" not in str(sent) and "encrypted" not in str(sent)
    assert_valid_history(sent[1:])


async def test_answers_without_the_web_when_anthropic_refuses_it(hub_calls):
    import anthropic
    import httpx

    class Refuses(Tooled):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if tool(self.given[-1], "web_search"):
                raise anthropic.BadRequestError("Web search is not enabled for this organization", body=None,
                                                response=httpx.Response(400, request=httpx.Request("POST", "https://x.test")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    model = Refuses(replies=[ai(text="From what I know.")], seen=[], given=[], containers=[])
    view = await ChatService(build_graph(model, InMemorySaver()), MemoryStore()).ask(AGENT, "rates?", None)
    assert view["messages"][-1]["text"] == "From what I know."


async def test_site_lists_fetch_only_and_fetch_refused(hub_calls):
    svc, model, store = tooled([ai(text="a"), ai(text="b"), ai(text="c")])
    await store.save_rules(rules(sitesMode="only", sites=["freddiemac.com", "chicago.gov"]), "Olive")
    view = await svc.ask(AGENT, "rates?", None)
    assert tool(model.given[0], "web_search")["allowed_domains"] == ["freddiemac.com", "chicago.gov"]
    assert tool(model.given[0], "web_fetch")["allowed_domains"] == ["freddiemac.com", "chicago.gov"]
    assert "blocked_domains" not in tool(model.given[0], "web_search")
    prompt = model.seen[0][0].content
    assert "You can search the web" in prompt and "read a whole web page" in prompt and "can't search the web" not in prompt

    await store.save_rules(rules(webSearch=False, sitesMode="block", sites=["badsite.com"]), "Olive")
    await svc.ask(AGENT, "read https://example.com/a", view["id"])
    assert tool(model.given[1], "web_search") is None and tool(model.given[1], "web_fetch")["blocked_domains"] == ["badsite.com"]
    prompt = model.seen[1][0].content
    assert "can't search the web, but you can read a web page" in prompt and "You can search the web" not in prompt

    await store.save_rules(rules(webSearch=False, webFetch=False), "Olive")
    await svc.ask(AGENT, "and?", view["id"])
    assert model.given[2][-1].get("name") not in ("web_search", "web_fetch")
    assert "You can't search the web." in model.seen[2][0].content


async def test_answers_without_fetch_when_anthropic_refuses_only_that(hub_calls):
    import anthropic
    import httpx

    class Refuses(Tooled):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if tool(self.given[-1], "web_fetch"):
                raise anthropic.BadRequestError("web fetch is not enabled", body=None,
                                                response=httpx.Response(400, request=httpx.Request("POST", "https://x.test")))
            return super()._generate(messages, stop, run_manager, **kwargs)

    model = Refuses(replies=[ai(text="Searched only.")], seen=[], given=[], containers=[])
    view = await ChatService(build_graph(model, InMemorySaver()), MemoryStore()).ask(AGENT, "rates?", None)
    assert view["messages"][-1]["text"] == "Searched only."
    assert tool(model.given[-1], "web_search") and not tool(model.given[-1], "web_fetch")


def filtered(cid: str, expires: str, words: str) -> AIMessage:
    """A search run by the filtering code: its blocks carry a caller, and the reply names the container."""
    caller = {"type": "code_execution_20260120", "tool_id": f"{cid}-code"}
    content = [
        {"type": "server_tool_use", "id": f"{cid}-code", "name": "code_execution", "input": {"code": "search()"}},
        {"type": "server_tool_use", "id": cid, "name": "web_search", "input": {"query": "rates"}, "caller": caller},
        {"type": "web_search_tool_result", "tool_use_id": cid, "caller": caller, "content": [
            {"type": "web_search_result", "url": "https://rates.example/a", "title": "Rates", "encrypted_content": "x"}]},
        {"type": "code_execution_tool_result", "tool_use_id": f"{cid}-code", "content": {"type": "code_execution_result", "stdout": "6.1%"}},
        cited(words),
    ]
    return AIMessage(content=content, response_metadata={"stop_reason": "end_turn", "container": {"id": f"ctr-{cid}", "expires_at": expires}})


async def test_filtering_container_goes_back_while_it_lives(hub_calls):
    from datetime import UTC, datetime, timedelta

    later = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    svc, model, _ = tooled([filtered("s1", later, "Six percent."), ai(text="ok")])
    view = await svc.ask(AGENT, "rates?", None)
    assert model.containers[0] is None
    assert view["messages"][-1]["steps"] == ["Searched the web"] and view["messages"][-1]["sources"]
    await svc.ask(AGENT, "and now?", view["id"])
    assert model.containers[1] == "ctr-s1"
    assert "code_execution_tool_result" in str(model.seen[1]) and "encrypted_content" in str(model.seen[1])
    assert_valid_history(model.seen[1][1:])


async def test_expired_container_leaves_earlier_findings_out(hub_calls):
    from datetime import UTC, datetime, timedelta

    gone = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    svc, model, _ = tooled([filtered("s1", gone, "Six percent."), ai(text="ok")])
    view = await svc.ask(AGENT, "rates?", None)
    await svc.ask(AGENT, "and now?", view["id"])
    sent = model.seen[1]
    assert model.containers[1] is None
    assert "Six percent." in str(sent) and "server_tool_use" not in str(sent) and "encrypted" not in str(sent)
    assert "code_execution" not in str(sent)
    assert_valid_history(sent[1:])
    # The chat still shows what was found.
    assert (await svc.thread(AGENT, view["id"]))["messages"][1]["sources"]


async def test_reading_a_page_shows_as_a_step(hub_calls):
    page = AIMessage(content=[
        {"type": "server_tool_use", "id": "f1", "name": "web_fetch", "input": {"url": "https://example.com/a"}},
        {"type": "web_fetch_tool_result", "tool_use_id": "f1", "content": {
            "type": "web_fetch_result", "url": "https://example.com/a", "content": {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "Hi"}}}},
        {"type": "text", "text": "The page says hi."},
    ], response_metadata={"stop_reason": "end_turn"})
    svc, _, _ = tooled([page])
    view = await svc.ask(AGENT, "read https://example.com/a", None)
    assert view["messages"][-1]["steps"] == ["Read a web page"]


async def test_filtered_search_without_citations_lists_what_it_searched(hub_calls):
    """Filtered search can't cite (the code read the results): the reply lists the top pages found, one per site."""
    caller = {"type": "code_execution_20260120", "tool_id": "code1"}

    def results(*urls: str) -> list[dict]:
        return [{"type": "web_search_result", "url": u, "title": f"Page {i}", "encrypted_content": "x"} for i, u in enumerate(urls)]

    reply = AIMessage(content=[
        {"type": "server_tool_use", "id": "code1", "name": "code_execution", "input": {"code": "search()"}},
        {"type": "web_search_tool_result", "tool_use_id": "s1", "caller": caller,
         "content": results("https://a.example/1", "https://www.b.example/1", "https://a.example/2")},
        {"type": "web_search_tool_result", "tool_use_id": "s2", "caller": caller, "content": results("https://b.example/2", "https://c.example/1")},
        {"type": "text", "text": "Rates are about 6.1%.", "citations": None},
    ], response_metadata={"stop_reason": "end_turn"})
    svc, _, _ = tooled([reply, searched("s3", words=[cited("Six percent.")])])
    view = await svc.ask(AGENT, "rates?", None)
    shown = view["messages"][-1]
    assert shown["sourcesSearched"] is True
    assert [s["url"] for s in shown["sources"]] == ["https://a.example/1", "https://b.example/2", "https://c.example/1"]
    view = await svc.ask(AGENT, "again?", view["id"])  # cited answers keep their citations, not marked as searched
    assert "sourcesSearched" not in view["messages"][-1] and view["messages"][-1]["sources"][0]["url"] == "https://rates.example/a"
