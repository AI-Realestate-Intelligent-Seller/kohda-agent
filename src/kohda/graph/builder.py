"""Kohda's LangGraph agent: the graph and its two nodes.

    START → agent ──(tool calls)──▶ tools ──▶ agent … ──(answer)──▶ END
                                      │
                                      └─ a change was proposed: interrupt() and wait for Confirm / Cancel

Four tools, the same for everyone (so the prompt cache stays warm):
  load_skill(name)                       read a skills/*.md file; unlocks the endpoints it lists
  api_read(path)                         GET from the app's API as the person
  api_action(method, path, body, summary) a change; runs only after the person taps Confirm
                                          (or at once, for the few harmless ones AGENT.md lists under 'instant')
  show_buttons(buttons)                  tappable choices and links under the reply
  ask_questions(questions)               a box for each answer under the reply (standalone Kohda)
  remember(note) / forget(note_id)       notes about the person kept across chats (see chat context)
and, when the admin allows them (chat/rules.py), Anthropic's own web search and web fetch (read a page), which run on their
side within a model call. Both filter what they find with code in a short-lived Anthropic container (see answer()).
The sandbox (code execution, also an admin switch) runs Claude's own code in that container; the files it writes are
handed to the person after each reply (sandbox.py).

The pieces: tools.py (Kohda's tools), web.py (search and fetch), history.py (reading the messages),
state.py (State and Ctx), model.py (the Claude model)."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import anthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from kohda import connectors
from kohda.agent_folder.skills import agent as profile
from kohda.agent_folder.skills import check, language_rule, own, system_prompt
from kohda.agents import chat as agents_chat
from kohda.attachments import image_maker
from kohda.cloud import connections as linked
from kohda.code import github
from kohda.coding import chat as coding_chat
from kohda.connectors.http import ToolError
from kohda.core.errors import KohdaError
from kohda.core.trace import brief, indent, took, traced
from kohda.database import chat as databases
from kohda.graph.history import (
    NO_WORDS,
    answered,
    last_question,
    tokens_of,
    turn_searches,
)
from kohda.graph.sandbox import code_tool, delete_after, deliver, file_ids
from kohda.graph.sandbox_progress import SAVING_FILES
from kohda.graph.state import Ctx, State
from kohda.graph.tools import (
    IMAGE_TOOL,
    RAG_TOOLS,
    SHOWS,
    STOPPED,
    clean_buttons,
    clean_questions,
    fill_ids,
    tool_result,
    tools_for,
)
from kohda.graph.web import (
    container_of,
    for_model,
    ran_code,
    searches_in,
    web_fetch,
    web_search,
)
from kohda.hub import client as hub_api
from kohda.panel import owner, remote
from kohda.panel import service as panels
from kohda.projects import service as projects
from kohda.projects import tools as project_tools
from kohda.rag import runtime as rag_runtime
from kohda.rag.config import rag_settings
from kohda.rag.memory.summarize import compress
from kohda.storage.store import Proposal

log = logging.getLogger("kohda")
CANCELLED = "Not done: the person tapped Cancel. Nothing was changed."
EXPIRED = "Not done: the person asked something else instead of confirming. Nothing was changed."
SKIPPED = "Not run: the person didn't confirm the change proposed with it."
LAST_STEPS = 3  # this few left (LangGraph's count): no more tools, answer with what there is
WRAP_UP = ("[From the system, not the person: you have used all the steps for this one go, so no tool can run now. Answer from what you already "
           "found and did. Give every result you have. If parts of the request are still open, list them and say that they can write \"continue\" "
           "and you will do those next. Don't ask them to shorten or narrow the request.]")
OKAY = "Okay, I didn't change anything."


def _project_tools(ctx: Any, only_app: bool = False) -> list[dict]:
    """A project chat's tools: the code and the coding desk for the team, the app's own actions for its chat panel.
    `only_app`: an agent is at work, so just those actions."""
    if not ctx.project:
        return []
    if only_app:
        if not (ctx.project.panel and ctx.project.actions):
            return []
        return panels.app_tools(ctx.project.folder) if ctx.project.folder else [panels.APP_TOOL]
    if not ctx.project.repo:  # an app that describes itself: no code to read or change
        team = databases.tools_for(ctx.project)
        app = panels.app_tools(ctx.project.folder) if ctx.project.folder else [panels.APP_TOOL]
        return [*(app if ctx.project.actions else []), *team] if ctx.project.panel else team
    team = [*([] if ctx.project.own else project_tools.TOOLS), *coding_chat.tools_for(ctx.caller), *databases.tools_for(ctx.project)]
    if ctx.project.panel:  # the app's actions; its owner (verified email) also gets the code and the coding desk
        app = [panels.APP_TOOL] if ctx.project.actions else []
        return [*app, *team] if ctx.caller.coder else [*app, owner.TOOL] if owner.offered(ctx.caller) else app
    return team


async def _owner_github_works(caller: Any) -> bool:
    from kohda.coding import github as desk_github

    owner = coding_chat.as_member(caller)
    return "github" in await linked.connected(owner) and await desk_github.works(owner)


def build_graph(model: BaseChatModel, checkpointer: Any):
    r = rag_runtime.rag()  # started before the graph (main.lifespan); None = Kohda as before
    tools_given = tools_for(profile()) + (r.tools() if r else [])
    lean = bool(r) and rag_settings().prompt_mode == "lean"

    @traced(what="one call to Claude: instructions + history + tools in, a reply out")
    async def answer(ctx: Ctx, messages: list[AnyMessage], last: bool = False) -> Any:
        limit = agents_chat.allowed(ctx.agents, messages)  # an agent at work: only its tools (None = no agent)

        def may(group: str) -> bool:
            return limit is None or group in limit

        searches, fetches = (ctx.searches, ctx.fetches) if may("web") else (0, 0)
        web = ([web_search(searches, ctx.sites)] if searches else []) + ([web_fetch(fetches, ctx.sites)] if fetches else [])
        code = [code_tool()] if ctx.sandbox and may("files") else []
        pictures = [IMAGE_TOOL] if ctx.images and may("images") else []
        pictures += connectors.tools_for({a: v for a, v in ctx.connected.items() if may(a)}, {a for a in ctx.can_connect if may(a)})
        project = ctx.project if limit is None or (ctx.project and ctx.project.panel) else None  # an app's agent works on the app
        # Their chosen languages go last: the shared instructions before them stay the same for everyone.
        reading = limit is None and github.allowed(ctx.caller)  # admins: read the code on GitHub
        # A project chat's project goes last too (after the languages): the shared part before it stays cached.
        system = SystemMessage(system_prompt(ctx.caller.is_staff, search=bool(searches), fetch=bool(fetches), rag=bool(r) and limit is None, lean=lean,
                                             code=reading, sandbox=bool(code))
                               + language_rule(ctx.caller.languages)
                               + (f"\n\n{project.prompt}" if project else "")
                               + (ctx.agents.prompt if ctx.agents else ""))
        if r:  # a long chat: its start goes as a summary (RAG_SUMMARIES_ENABLED); the saved chat is unchanged
            messages = await compress(r, r.scope(ctx.caller), ctx.thread_id, messages)
        # The search and fetch tools filter what they find with code in an Anthropic container, and the sandbox runs
        # Claude's code there. Its id goes back with the request while it lives (within a question it always does).
        # Once it has expired (or a newer container replaced it), earlier questions' parts that code made can't be sent
        # back: their words stay, what was found or run is left out (and the sandbox's files are deleted then).
        container, expires = container_of(messages)
        alive = bool(container) and (expires is None or expires > datetime.now(UTC) + timedelta(minutes=5))
        older = messages[: last_question(messages)]
        coded = [m for m in older if isinstance(m, AIMessage) and isinstance(m.content, list) and any(ran_code(b) for b in m.content)]
        old_web = not coded or (alive and all(container_of([m])[0] in (None, container) for m in coded))
        extra = {"container": container} if (web or code) and alive else {}
        if last:
            extra["tool_choice"] = {"type": "none"}
        ending = [HumanMessage(WRAP_UP)] if last else []  # only in this request: it isn't part of the chat
        # cache_control: Anthropic caches the instructions, tools and history up to the newest message.
        return await model.bind_tools([*(tools_given if limit is None else tools_for(profile())), *agents_chat.tools_for(ctx.agents, limit), *pictures, *(github.tools() if reading else []),
                                                                     *_project_tools(ctx, only_app=limit is not None), *web, *code]).ainvoke([system, *for_model(messages, bool(web), old_web, code=bool(code)), *ending],
                                                                    cache_control={"type": "ephemeral"}, **extra)

    @traced(what="graph node 'agent': ask Claude what to do next (answer, or call tools)")
    async def agent(state: State, runtime: Runtime[Ctx]) -> dict:
        ctx = runtime.context
        ctx.locked = False  # the step before (a change) is saved: Stop works at once again
        began = time.perf_counter()
        messages = state.get("messages", [])
        reply: Any = None
        last = state.get("remaining_steps", LAST_STEPS + 1) <= LAST_STEPS
        if last:
            log.warning("chat %s used its steps for this question: answering with what it has", ctx.thread_id)
        for tries in range(3):
            try:
                reply = await answer(ctx, messages, last)
                break
            except anthropic.BadRequestError as error:
                # Switched off in the Claude Console (Settings > Capabilities), or a site list the organization's
                # own web settings don't allow: answer without that tool rather than not at all.
                said = str(error)
                if ctx.sandbox and tries < 2 and re.search(r"code.?execution|container", said, re.IGNORECASE):
                    log.warning("Answering without the sandbox; check the Claude Console (code execution). %s", error)
                    ctx.sandbox = False
                    continue
                fetch = bool(ctx.fetches) and re.search(r"web.?fetch", said, re.IGNORECASE)
                web = (ctx.searches or ctx.fetches) and re.search(r"web.?(search|fetch)|domain", said, re.IGNORECASE)
                if tries == 2 or not web:
                    raise
                log.warning("Answering without %s; check the Claude Console (Settings > Capabilities) and Kohda's site list. %s",
                            "web fetch" if fetch else "the web", error)
                ctx.fetches = 0
                if not fetch:
                    ctx.searches = 0
        if isinstance(reply, AIMessage):
            calls = [c["name"] for c in reply.tool_calls]
            used = tokens_of(reply)
            log.info("Claude replied: stop=%s, %s, tokens in %s / out %s (cached %s)  %s", reply.response_metadata.get("stop_reason"),
                     f"tools {', '.join(calls)}" if calls else "no tools", used["input"], used["output"], used["cache_read"], took(began))
            await ctx.store.add_usage(ctx.thread_id, ctx.caller, ctx.model_name, 0, {**tokens_of(reply), "searches": searches_in(reply)})
            if file_ids(reply):  # the sandbox wrote files: hand them to the person, delete Anthropic's copies later
                runtime.stream_writer({"sandbox": SAVING_FILES})  # the chat's activity line while they're copied
                handed = await deliver(ctx.caller, reply)
                reply.additional_kwargs["sandboxFiles"] = handed
                delete_after([f["fileId"] for f in handed], container_of([reply])[1])
        return {"messages": [reply], "halt": False}

    @traced(what="graph node 'tools': run the tool calls Claude asked for")
    async def tools(state: State, runtime: Runtime[Ctx]) -> dict:
        ctx = runtime.context
        staff = ctx.caller.is_staff
        # Whose skills: this Kohda's own folder, or the ones the app around this chat sent.
        app_folder = ctx.project.folder if ctx.project else None
        skill = (app_folder or own()).skill
        sees_all = ctx.project.staff if app_folder else staff
        shared = ctx.caller.guarded  # others can read the answer: no private skills
        last = state["messages"][-1]
        assert isinstance(last, AIMessage)
        loaded = list(state.get("skills", []))
        usable = [n for n in loaded if not (shared and (s := skill(n, sees_all)) and s.private)]
        results: dict[str, ToolMessage] = {}
        reads: list[tuple[str, str, str, Any]] = []  # (call id, method, path, body): lookups and instant changes
        notes: list[tuple[str, str, str]] = []  # (call id, "remember" | "forget", text or note id)
        knowledge: list[tuple[str, str, dict]] = []  # (call id, tool, args): RAG searches, read-only
        code: list[tuple[str, str, dict]] = []  # (call id, tool, args): reading the code on GitHub, read-only
        apps: list[tuple[str, str, dict]] = []  # (call id, tool, args): reading the person's Google / GitHub, read-only
        project_calls: list[tuple[str, str, dict]] = []  # (call id, tool, args): a project chat's code, read-only
        proposals: list[Proposal] = []

        for bad in last.invalid_tool_calls:
            if bad.get("id"):
                results[bad["id"]] = tool_result(bad["id"], "That call was cut off or malformed. Try again.", True)

        # Resumed after a Confirm card: a connected app's change stays exactly as the card showed it, whatever was
        # connected, disconnected or made the default since.
        limit = agents_chat.allowed(ctx.agents, state["messages"])  # an agent at work: only its tools (None = no agent)
        saved = ({a["tool_call_id"]: a for a in await ctx.store.thread_actions(ctx.thread_id)}
                 if limit is not None or any(c["name"] in (*connectors.CHANGES, *agents_chat.CHANGES, panels.APP_TOOL["name"]) for c in last.tool_calls) else {})
        shown_before = {i: a for i, a in saved.items() if a["path"] in (connectors.ACTION, agents_chat.ACTION, panels.ACTION)}
        working = False  # an agent was brought in by this very step
        for call in last.tool_calls:
            cid, name, args = call["id"], call["name"], call.get("args") or {}
            log.debug("%s· tool call %s(%s)", indent(), name, ", ".join(f"{k}={brief(v, 60)}" for k, v in args.items()))
            # Already on a Confirm card: it was allowed when it was shown, and the person decides on that.
            if cid not in saved and (no := agents_chat.refusal(name, args, ctx.agents, limit)):
                results[cid] = tool_result(cid, no, True)
            elif name == "load_skill":
                found = skill(str(args.get("name", "")), sees_all)
                if not found:
                    results[cid] = tool_result(cid, "No such skill for this person. Use a name from 'Skills you can load'.", True)
                elif shared and found.private:
                    results[cid] = tool_result(cid, f"{found.title} can't be used in a shared Slack channel, where others read the answer. "
                                           f"Tell the person to ask in a direct message to {profile().name} or in the {profile().app} chat.", True)
                else:
                    loaded = loaded if found.name in loaded else [*loaded, found.name]
                    usable = usable if found.name in usable else [*usable, found.name]
                    results[cid] = tool_result(cid, f"# {found.title} (skill loaded)\n\n{found.body}")
            elif name == "api_read":
                path = str(args.get("path", ""))
                _, error = check("GET", path, usable, staff)
                if error:
                    results[cid] = tool_result(cid, error, True)
                else:
                    reads.append((cid, "GET", path, None))
            elif name == "api_action":
                method, path = str(args.get("method", "")).upper(), str(args.get("path", ""))
                summary = " ".join(str(args.get("summary", "")).split())
                body = args.get("body")
                found, error = check(method, path, usable, staff)
                if method == "GET":
                    error = "Use api_read to look things up; api_action is only for changes."
                elif not error and not (5 <= len(summary) <= 300):
                    error = "Write a summary of 5 to 300 characters saying what will happen."
                elif not error and body is not None and not isinstance(body, dict):
                    error = "body must be a JSON object."
                if error or not found:
                    results[cid] = tool_result(cid, error or "Not allowed.", True)
                elif profile().is_instant(method, path):
                    reads.append((cid, method, path, fill_ids(body, cid)))
                else:
                    proposals.append(Proposal(cid, found.name, method, path, fill_ids(body, cid), summary))
            elif name == "make_image" and ctx.images:
                prompt = " ".join(str(args.get("prompt", "")).split())
                summary = " ".join(str(args.get("summary", "")).split())
                if not (3 <= len(prompt) <= 2000):
                    results[cid] = tool_result(cid, "Write a prompt of 3 to 2000 characters saying what the picture should look like.", True)
                elif not (5 <= len(summary) <= 300):
                    results[cid] = tool_result(cid, "Write a summary of 5 to 300 characters saying what will be made.", True)
                else:
                    body = {"prompt": prompt, **{k: str(args[k]).strip()[:100] for k in ("image", "name") if args.get(k)}}
                    proposals.append(Proposal(cid, "Edit an image" if body.get("image") else "Make an image", "POST",
                                              image_maker.ACTION, body, summary))
            elif name in connectors.READS and connectors.provider_of(name) in ctx.connected:
                apps.append((cid, name, args))
            elif cid in shown_before:
                was = shown_before[cid]
                proposals.append(Proposal(cid, was["skill"], was["method"], was["path"], was["body"], was["summary"]))
            elif name in agents_chat.READS and ctx.agents:
                text, bad, artifact = await agents_chat.read(ctx.caller, name, args)
                if artifact and working:
                    text, bad, artifact = "Another agent is already working on this question.", True, None
                working = working or bool(artifact)
                results[cid] = tool_result(cid, text, bad, artifact)
            elif name in agents_chat.CHANGES and ctx.agents:
                summary = " ".join(str(args.get("summary", "")).split())
                try:
                    label, body = await agents_chat.propose(ctx.caller, name, args)
                    if not (5 <= len(summary) <= 300):
                        raise KohdaError(400, "bad_request", "Write a summary of 5 to 300 characters saying what will happen.")
                    proposals.append(Proposal(cid, label, "POST", agents_chat.ACTION, body, summary))
                except KohdaError as e:
                    results[cid] = tool_result(cid, e.message, True)
            elif name in connectors.CHANGES and connectors.provider_of(name) in ctx.connected:
                label, _, problem = connectors.CHANGES[name]
                summary = " ".join(str(args.get("summary", "")).split())
                args, error = connectors.choose(name, args, ctx.connected)  # which account, on the card
                error = error or problem({k: v for k, v in args.items() if k != "summary"})
                if not error and not (5 <= len(summary) <= 300):
                    error = "Write a summary of 5 to 300 characters saying what will happen."
                if error:
                    results[cid] = tool_result(cid, error, True)
                else:
                    body = {"tool": name, "args": {k: v for k, v in args.items() if k != "summary"}}
                    proposals.append(Proposal(cid, label, "POST", connectors.ACTION, body, summary))
            elif name == "connect_account":
                which = str(args.get("provider", ""))
                if which not in ctx.can_connect:
                    results[cid] = tool_result(cid, "That app can't be connected on this Kohda.", True)
                elif which == "github" and ctx.caller.coder and await _owner_github_works(ctx.caller):
                    results[cid] = tool_result(cid, "Not needed: their GitHub is already connected in Kohda, and coding tasks in "
                                               "this app use it. Don't ask them to connect it; for a change to the app, use coding_start.")
                else:
                    ws, _, person = ctx.caller.id.partition(":")
                    if which == "github" and ctx.caller.coder:  # the app's owner: for their coding tasks, so on their Kohda account
                        person = ctx.caller.coder
                    # A panel's popup and a Slack DM have no Kohda cookie: the link carries a ticket for this person.
                    # (Never in a shared Slack channel: there connect_account isn't offered at all.)
                    ticket = panels.is_panel(ctx.caller) or ctx.caller.channel == "slack_dm"
                    back = "/panel/connected" if panels.is_panel(ctx.caller) else f"/w/{ws}/chat/{ctx.thread_id}"
                    url = linked.start_link(ws, back, user_id=person if ticket else None)[which]
                    again = which in ctx.connected and not linked.several(which)  # Google's: this one again, or another account
                    label = f"{'Reconnect' if again else 'Connect'} {linked.LABELS[which]}"
                    results[cid] = tool_result(cid, f"A '{label}' button is shown under your reply. Tell the person to tap "
                                               "it, allow access on the next screen, then ask again.", False,
                                               {"connect": {"label": label, "kind": "open", "value": url}})
            elif name == owner.TOOL["name"] and ctx.project and owner.offered(ctx.caller):
                text, bad, who = await owner.confirm(ctx.caller, ctx.project.name, str(args.get("code") or ""))
                results[cid] = tool_result(cid, text, bad)
                if who:  # from here on they're the owner, in this same answer
                    ctx.caller = replace(ctx.caller, email_verified=True, coder=who.user.id, coder_role=who.role)
                    if full := await projects.find(ctx.caller, ctx.project.id):
                        ctx.project = await databases.attach(ctx.caller, await panels.brief(ctx.caller, full))
            elif name in ("remember", "forget"):
                value = " ".join(str(args.get("note" if name == "remember" else "note_id", "")).split())
                if not value or len(value) > 300:
                    results[cid] = tool_result(cid, "Give a note of 1 to 300 characters." if name == "remember" else "Give the note's id.", True)
                else:
                    notes.append((cid, name, value))
            elif name in RAG_TOOLS and r:
                knowledge.append((cid, name, args))
            elif name in github.CODE_TOOLS:
                code.append((cid, name, args))
            elif name == panels.APP_TOOL["name"] and ctx.project and ctx.project.panel:
                error, browser_call, label = panels.check_call(ctx.project, args, usable)
                summary = " ".join(str(args.get("summary", "")).split())[:300]
                if error:
                    results[cid] = tool_result(cid, error, True)
                else:
                    browser_call = fill_ids(browser_call, cid)
                    if browser_call["method"] != "GET" and len(summary) < 5:  # type: ignore[index]
                        results[cid] = tool_result(cid, "Write a summary of 5 to 300 characters saying what will happen.", True)
                    else:
                        proposals.append(Proposal(cid, label, browser_call["method"], panels.ACTION, browser_call,  # type: ignore[index]
                                                  summary or label))
            elif (name in project_tools.NAMES or name in coding_chat.READS) and ctx.project and (not ctx.project.panel or ctx.caller.coder):
                project_calls.append((cid, name, args))
            elif name in coding_chat.LABELS and ctx.project and (not ctx.project.panel or ctx.caller.coder):
                summary = " ".join(str(args.get("summary", "")).split())
                error = coding_chat.problem(name, args, ctx.caller)
                if not error and not (5 <= len(summary) <= 300):
                    error = "Write a summary of 5 to 300 characters saying what will happen."
                if error:
                    results[cid] = tool_result(cid, error, True)
                else:
                    body = {"tool": name, "project": ctx.project.id, "args": {k: v for k, v in args.items() if k != "summary"}}
                    proposals.append(Proposal(cid, coding_chat.LABELS[name], "POST", coding_chat.ACTION, body, summary))
            elif name in databases.READS and ctx.project and ctx.project.database:
                project_calls.append((cid, name, args))
            elif name == databases.CHANGE and ctx.project and ctx.project.database_changes:
                summary = " ".join(str(args.get("summary", "")).split())
                error = databases.problem(args, ctx.project.database_engine)
                if not error and not (5 <= len(summary) <= 300):
                    error = "Write a summary of 5 to 300 characters saying what will change."
                if error:
                    results[cid] = tool_result(cid, error, True)
                else:
                    body = databases.card(ctx.project, args)
                    proposals.append(Proposal(cid, databases.LABEL, "POST", databases.ACTION, body, summary))
            elif name == "show_buttons":
                shown = clean_buttons(args)
                # Buttons are never the whole reply: with no words yet this turn, the model writes them first.
                results[cid] = (tool_result(cid, shown, True) if isinstance(shown, str)
                                else tool_result(cid, NO_WORDS) if not answered(state["messages"])
                                else tool_result(cid, "Shown under your reply. Wait for the person now."))
            elif name == "ask_questions":
                asked = clean_questions(args)
                results[cid] = (tool_result(cid, asked, True) if isinstance(asked, str)
                                else tool_result(cid, NO_WORDS) if not answered(state["messages"])
                                else tool_result(cid, "Shown under your reply. Wait for their answers now."))
            else:
                results[cid] = tool_result(cid, f"Unknown tool {name}.", True)

        halt = False
        extra: list[AnyMessage] = []
        if proposals:
            # Runs again from the top when resumed: everything above is free of side effects, and this insert is idempotent.
            await ctx.store.add_proposals(ctx.thread_id, ctx.caller, proposals)
            log.info("waiting for Confirm: %s", ", ".join(f"{p.method} {p.path}" for p in proposals))
            decision = interrupt({"actions": [p.tool_call_id for p in proposals]})
            kind = decision.get("decision") if isinstance(decision, dict) else None
            log.info("resumed with %s: %d change(s)", kind, len(proposals))
            if kind == "confirm":
                claimed = {a["tool_call_id"]: a for a in await ctx.store.thread_actions(ctx.thread_id) if a["status"] == "running"}
                for p in proposals:  # one after another, in the order proposed
                    row = claimed.get(p.tool_call_id)
                    if not row:
                        results[p.tool_call_id] = tool_result(p.tool_call_id, "Not run: it was no longer waiting for Confirm.", True)
                        continue
                    if ctx.stop and ctx.stop.is_set():  # stopped while an earlier change of these was running
                        await ctx.store.finish(row["id"], "cancelled", STOPPED)
                        results[p.tool_call_id] = tool_result(p.tool_call_id, STOPPED, True)
                        continue
                    # Making a picture can be stopped (nothing is saved yet); any other change runs to its end.
                    ctx.locked = ctx.locked or p.path != image_maker.ACTION
                    if p.path == connectors.ACTION:
                        ok, text = await connectors.run_action(ctx.caller, {**p.body, "call": row["id"]})
                        done = "Done: "
                    elif p.path == agents_chat.ACTION:
                        ok, text = await agents_chat.run_action(ctx.caller, p.body)
                        done = "Done: "
                    elif p.path == panels.ACTION:  # the app's page ran it (with the person's session) and sent the answer
                        got = ((decision.get("browser") or {}).get(row["id"]) if ctx.caller.channel == "panel"
                               else await remote.run(ctx.caller, row["body"]))  # in Slack there is no page: Kohda calls the app
                        ok, text = panels.answer_text(got, shrink=bool(app_folder))
                        done = "The app answered: "
                        if p.method != "GET" and isinstance(got, dict) and ctx.caller.panel_project and panels._repo:
                            await panels.repo().count(ctx.caller.panel_project, ctx.caller.id.partition(":")[2], actions=1)
                    elif p.path == coding_chat.ACTION:
                        ok, text = await coding_chat.run_action(ctx.caller, p.body)
                        done = "Done: "
                    elif p.path == databases.ACTION and ctx.project:
                        ok, text = await databases.run_action(ctx.caller, ctx.project.id, p.body, p.summary)
                        done = "Done: "
                    elif p.path == image_maker.ACTION:
                        runtime.stream_writer({"sandbox": "Making the image…"})
                        ok, text = await image_maker.run(ctx.caller, p.body)
                        done = "Done. The image is saved and shown under your reply: "
                    else:
                        ok, text = await hub_api.call(ctx.caller, p.method, p.path, p.body)
                        done = f"Done. {profile().App} answered: "
                    await ctx.store.finish(row["id"], "done" if ok else "failed", text[:2000])
                    ctx.locked = True  # it happened: this step ends normally, so the chat keeps its result
                    results[p.tool_call_id] = tool_result(p.tool_call_id, (done if ok else "Failed: ") + text, not ok)
            else:
                note = CANCELLED if kind == "cancel" else EXPIRED
                for p in proposals:
                    results[p.tool_call_id] = tool_result(p.tool_call_id, note)
                for cid, *_ in [*reads, *notes, *knowledge, *code, *apps, *project_calls]:
                    results[cid] = tool_result(cid, SKIPPED)
                reads, notes, knowledge, code, apps, project_calls = [], [], [], [], [], []
                halt = True
                if kind == "cancel":
                    extra.append(AIMessage(content=OKAY))

        if reads:
            # Runs only after any Confirm above, so a node replayed on resume never repeats an instant change.
            ctx.locked = ctx.locked or any(m != "GET" for _, m, _, _ in reads)
            answers = await asyncio.gather(*(hub_api.call(ctx.caller, m, path, body) for _, m, path, body in reads))
            for (cid, m, _, _), (ok, text) in zip(reads, answers, strict=True):
                results[cid] = tool_result(cid, text if m == "GET" or not ok else f"Done. {profile().App} answered: {text}", not ok)

        if code:  # read-only, so all at once
            texts = await asyncio.gather(*(github.run_tool(ctx.caller, name, args) for _, name, args in code))
            for (cid, _, _), (text, bad) in zip(code, texts, strict=True):
                results[cid] = tool_result(cid, text, bad)

        if project_calls and projects.repo():  # the project's saved code, read-only, so all at once
            found = projects.repo()
            async def project_tool(name: str, args: dict) -> tuple[str, bool]:
                if name in coding_chat.READS:
                    return await coding_chat.status(ctx.caller, ctx.project.id, args)  # type: ignore[union-attr]
                if name in databases.READS:
                    return await databases.run_read(ctx.caller, ctx.project, name, args)  # type: ignore[arg-type]
                return await project_tools.run_tool(found, ctx.project.id, name, args)  # type: ignore[arg-type, union-attr]

            texts = await asyncio.gather(*(project_tool(name, args) for _, name, args in project_calls))
            for (cid, _, _), (text, bad) in zip(project_calls, texts, strict=True):
                results[cid] = tool_result(cid, text, bad)

        if apps:  # the person's own Google / GitHub, read-only, so all at once

            async def read_app(name: str, args: dict) -> tuple[str, bool]:
                try:
                    return await connectors.read(ctx.caller, name, args, ctx.connected), False
                except ToolError as e:
                    return str(e), True

            texts = await asyncio.gather(*(read_app(name, args) for _, name, args in apps))
            for (cid, _, _), (text, bad) in zip(apps, texts, strict=True):
                results[cid] = tool_result(cid, text, bad)

        if knowledge and r:
            keys, numbered = turn_searches(state["messages"])
            emb = rer = searched = 0
            for cid, name, args in knowledge:  # one after another: each sees the searches before it (bounds, numbering)
                try:
                    text, artifact, bad = await r.run_tool(ctx.caller, name, args, thread_id=ctx.thread_id, offset=numbered,
                                                           app=profile().app, already=keys)
                except Exception:
                    log.exception("RAG tool %s failed", name)
                    text, artifact, bad = "Knowledge search isn't available right now. Answer without it or say so.", None, True
                if artifact and "key" in artifact:
                    keys.append(artifact["key"])
                    numbered += int(artifact.get("count", 0))
                    searched += 1
                    emb += int(artifact.get("embedding_tokens", 0))
                    rer += int(artifact.get("rerank_tokens", 0))
                results[cid] = tool_result(cid, text, bad, artifact)
            if searched and rag_settings().track_usage:
                await ctx.store.add_usage(ctx.thread_id, ctx.caller, None, 0, {"embedding_tokens": emb, "rerank_tokens": rer, "retrievals": searched})

        memory = r if r and rag_settings().memory_enabled else None
        for cid, kind, value in notes:
            if ctx.caller.guarded:  # others read the answer: never with either kind of notes
                results[cid] = tool_result(cid, "Notes aren't read or saved in a shared channel. Ask in a direct message.", True)
                continue
            if memory:
                if kind == "remember":
                    mid, what = await memory.remember(ctx.caller, value, ctx.message_id)
                    results[cid] = tool_result(cid, f"Saved as note {mid} ({what})." if mid else what, not mid)
                else:
                    gone = await memory.forget(ctx.caller, value)
                    results[cid] = tool_result(cid, "Forgotten." if gone else "No such note.", not gone)
                continue
            if kind == "remember":
                saved = await ctx.store.add_note(ctx.caller.id, value)
                results[cid] = (tool_result(cid, f"Saved as note {saved}.") if saved
                                else tool_result(cid, "Too many notes: forget an old one first.", True))
            else:
                gone = await ctx.store.forget_note(ctx.caller.id, value)
                results[cid] = tool_result(cid, "Forgotten." if gone else "No such note.", not gone)

        # Buttons alone end the turn: the reply that drew them already said everything (no extra, empty model turn).
        # With no words yet this turn, the model goes on once more to write them (the buttons are kept).
        if not halt and last.tool_calls and all(c["name"] in SHOWS for c in last.tool_calls) \
                and not last.invalid_tool_calls and all(results[c["id"]].status != "error" for c in last.tool_calls) \
                and answered(state["messages"]):
            halt = True

        if ctx.locked and ctx.stop and ctx.stop.is_set():  # stopped during a change: it's done, and the answer ends here
            halt = True
            extra.append(AIMessage(content="_Stopped._"))

        failed = [m for m in results.values() if m.status == "error"]
        log.info("tools ran: %d result(s)%s%s", len(results), f", {len(failed)} refused or failed" if failed else "", ", turn ends" if halt else "")
        ordered = [results[c["id"]] for c in last.tool_calls if c["id"] in results]
        ordered += [m for cid, m in results.items() if cid not in {c["id"] for c in last.tool_calls}]
        return {"messages": [*ordered, *extra], "skills": loaded, "halt": halt}

    @traced(what="edge after 'agent': tools if Claude called any, agent again on pause_turn, else the end")
    def after_agent(state: State) -> Literal["tools", "agent", "__end__"]:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage):
            return END
        if last.tool_calls or last.invalid_tool_calls:
            return "tools"
        # Anthropic pauses a long search turn; sending it back as it is lets Claude go on.
        return "agent" if last.response_metadata.get("stop_reason") == "pause_turn" else END

    @traced(what="edge after 'tools': the end if halted (buttons, Cancel), else back to 'agent'")
    def after_tools(state: State) -> Literal["agent", "__end__"]:
        return END if state.get("halt") else "agent"

    graph = StateGraph(State, context_schema=Ctx)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", after_agent)
    graph.add_conditional_edges("tools", after_tools)
    return graph.compile(checkpointer=checkpointer)
