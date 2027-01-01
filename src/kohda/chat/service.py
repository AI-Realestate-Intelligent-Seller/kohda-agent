"""A person's chat with Kohda: ask, confirm or cancel a proposed change, read and delete conversations.
Streaming answers go out through `emit`, one event at a time."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import anthropic
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from kohda.agent_folder.skills import agent
from kohda.agents import chat as agents_chat
from kohda.agents import service as agents
from kohda.attachments import files, image_maker, images
from kohda.chat.about import MARK, about_person, forget_about
from kohda.chat.context import (
    NO_NOTES,
    NOTES_MARK,
    attached_to,
    attachment_note,
    memory_note,
    said_before,
    with_recent,
)
from kohda.chat.keep import Keeping
from kohda.chat.presenter import (
    IMAGES_PATH,
    LOOKING,
    RAN_CODE,
    READ,
    READING,
    READING_FILE,
    SEARCHED,
    SEARCHING,
    SEARCHING_KNOWLEDGE,
    fields_of,
    present,
    skill_title,
)
from kohda.chat.rules import current
from kohda.cloud import connections
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.core.trace import traced
from kohda.database import chat as databases
from kohda.graph.model import model_failure
from kohda.graph.sandbox import CODE_NAMES, chat_file_ids
from kohda.graph.sandbox_progress import SandboxProgress
from kohda.graph.state import Ctx
from kohda.graph.tools import STOPPED
from kohda.graph.web import container_of
from kohda.panel import service as panels
from kohda.projects import service as projects
from kohda.rag import runtime as rag_runtime
from kohda.rag.config import rag_settings
from kohda.rag.retrieval import needs_knowledge
from kohda.storage.store import Store

log = logging.getLogger("kohda.chat")

Emit = Callable[[dict], None]
"""Where a streamed answer goes, one event at a time (see ChatService._stream)."""


def _delta(content: Any) -> tuple[str, int | None]:
    """The visible words in one streamed piece, spaces kept (thinking and tool input left out), and which block of the
    message they belong to."""
    if isinstance(content, str):
        return content, None
    blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return "".join(b.get("text") or "" for b in blocks), blocks[-1].get("index") if blocks else None


class Stopped(Exception):
    """The person tapped Stop. `said`: what the unfinished reply had written."""

    def __init__(self, said: str = ""):
        super().__init__("stopped")
        self.said = said


async def _until_stopped(stream: Any, ctx: Ctx) -> AsyncIterator[Any]:
    """The graph's events, until the person taps Stop (Stopped). A change that's running is finished first (ctx.locked)."""
    if ctx.stop is None:
        async for item in stream:
            yield item
        return
    tapped = asyncio.ensure_future(ctx.stop.wait())
    try:
        while True:
            step = asyncio.ensure_future(anext(stream))
            try:
                await asyncio.wait({step, tapped}, return_when=asyncio.FIRST_COMPLETED)
                if not step.done() and ctx.locked:
                    await asyncio.wait({step})
            finally:
                if not step.done():  # stopped (or this whole request was cancelled): end the graph's work too
                    step.cancel()
                    await asyncio.wait({step})
            if step.cancelled():
                raise Stopped
            try:
                item = step.result()
            except StopAsyncIteration:
                return
            yield item
            if tapped.done() and not ctx.locked:
                raise Stopped
    finally:
        tapped.cancel()
        await stream.aclose()


class ChatService(Keeping):
    def __init__(self, graph: Any, store: Store):
        self.graph = graph
        self.store = store
        self._stops: dict[str, asyncio.Event] = {}  # chat id → Stop, while its streamed answer runs (in this process)

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _cfg(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": settings().max_steps * 2 + 2}

    @traced(what="this run's context: web search and fetch limits left for today, the caller and the store")
    async def _ctx(self, caller: Caller, thread_id: str, message_id: str | None = None) -> Ctx:
        rules, _ = await current(self.store, caller)
        searches = rules.searchesPerQuestion if rules.webSearch else 0
        if searches and rules.searchesPerDay:
            searches = max(0, min(searches, rules.searchesPerDay - await self.store.searches_today(caller.id)))
        fetches = rules.fetchesPerQuestion if rules.webFetch else 0
        standalone = not agent().app_api
        # A shared Slack channel: others read the answer, so none of the person's own apps (their mail, their Slack…).
        private = standalone and not caller.guarded
        apps = await connections.connected(caller) if private else {}
        can = {p for p in connections.LABELS if connections.available(p) and connections.may_connect(p, caller.role)} if private and caller.channel != "slack_channel" and connections.owner(caller) else set()  # anyone could open a connect link there
        if panels.is_panel(caller) and caller.channel != "panel":  # an app's user in Slack: a key is pasted in the app's own chat
            can = {p for p in can if connections.APPS[p].kind != "key"}
        project = await projects.for_thread(caller, thread_id)
        if panels.is_panel(caller):  # an app's own user, in its chat panel: the panel's brief, never the code tools
            found = project or await projects.find(caller, caller.panel_project)
            brief = await panels.brief(caller, found) if found else None
        else:
            brief = await projects.brief(project) if project else None
        brief = await databases.attach(caller, brief)
        helpers = await agents_chat.brief(caller, thread_id, in_project=bool(project))
        # A plain chat of one of Kohda's developers (an agent's own chat has only that agent's tools):
        if not brief and not (helpers and helpers.own) and (mine := await projects.own(caller, create=True)):
            brief = projects.own_brief(mine)
            if caller.role not in ("owner", "admin"):  # a plain member here: still a developer of Kohda
                caller = replace(caller, coder=caller.id.partition(":")[2], coder_role=caller.role)
        return Ctx(caller=caller, store=self.store, thread_id=thread_id, model_name=settings().model, searches=searches,
                   fetches=fetches, sites=(rules.sitesMode, list(rules.sites)), sandbox=rules.sandbox,
                   # an app that makes its own images uses its own way
                   images=rules.images and image_maker.ready() and standalone and not (
                       brief and brief.folder and brief.folder.title_for("POST", IMAGES_PATH, True)),
                   connected=apps,
                   can_connect=frozenset(can), message_id=message_id, project=brief,
                   agents=helpers)

    @staticmethod
    async def _agent_here(caller: Caller, thread_id: str) -> None:
        """A chat with an agent goes on only while the person can still use that agent."""
        found = await agents.of_thread(agents.person(caller), thread_id)
        if found and not found[1]:
            raise KohdaError(409, "agent_removed", f"{found[0].name} was removed, so this chat can't go on. Start a new chat.")

    @traced(what="the chat, if it belongs to this person (404 otherwise)")
    async def _own(self, caller: Caller, thread_id: str) -> dict:
        row = await self.store.get_thread(caller.id, thread_id)
        if not row:
            raise KohdaError(404, "not_found", "Conversation not found.")
        return row

    @traced
    async def _stream(self, ctx: Ctx, payload: Any, emit: Emit) -> None:
        """Run the graph, passing on the words as the model writes them:
          {"type": "text", "text": …}     more of the answer (a later message of the same turn starts with a blank line)
          {"type": "steps", "steps": […]} what has been looked up or done so far, and what the sandbox is doing now
        The final thread, with buttons and the Confirm card, is what ask/confirm return."""
        said = ""  # the reply being written, for Stop to keep
        writing: str | None = None  # the message being written, and its block (words cited from the web come in several)
        block: int | None = None
        spoke = False
        turn: list[Any] = []
        steps: list[str] = []  # done and in-progress steps, as the chat will keep them
        sandbox: str | None = None  # the sandbox's current step (one line that changes; graph/sandbox_progress.py)
        sent: list[str] = []
        progress = SandboxProgress(reusing=await self._sandbox_alive(ctx.thread_id))

        def show() -> None:
            nonlocal sent
            shown = steps
            if sandbox:  # in place of "Ran code in the sandbox" while it works again, else at the end
                shown = [sandbox if s == RAN_CODE else s for s in steps] if RAN_CODE in steps else [*steps, sandbox]
            if shown != sent:
                sent = shown
                emit({"type": "steps", "steps": shown})

        events = _until_stopped(self.graph.astream(payload, self._cfg(ctx.thread_id), context=ctx,
                                                   stream_mode=["messages", "updates", "custom"]), ctx)
        while True:
            try:
                mode, data = await anext(events)
            except StopAsyncIteration:
                return
            except Stopped:
                raise Stopped(said) from None
            if mode == "custom":  # the graph's own progress notes (saving the sandbox's files)
                if isinstance(data, dict) and data.get("sandbox"):
                    sandbox = str(data["sandbox"])
                    show()
                continue
            if mode == "messages":
                message = data[0]
                if not isinstance(message, AIMessage):
                    continue
                used = {b.get("name") for b in message.content if isinstance(b, dict) and b.get("type") == "server_tool_use"}
                # The web tools' filtering code (code_execution…) counts as searching; Claude's own code is the sandbox.
                coding = used & set(CODE_NAMES)
                news = [live for wanted, live, done in ((used - {"web_fetch"} - coding, SEARCHING, SEARCHED), ("web_fetch" in used, READING, READ))
                        if wanted and live not in steps and done not in steps]
                if news:
                    steps = [*steps, *news]
                if (label := progress.feed(message.content)) is not None:
                    sandbox = label
                show()
                text, index = _delta(message.content)
                follows = message.id == writing and (index is None or block is None or index <= block + 1)
                if not follows:
                    if not text.strip():
                        continue  # nothing visible from this part yet
                    writing, said = message.id, ""
                    text = ("\n\n" if spoke else "") + text.lstrip()
                if index is not None:
                    block = index
                if text:
                    spoke = True
                    said += text
                    emit({"type": "text", "text": text})
            else:
                for update in data.values():
                    if isinstance(update, dict):
                        turn += update.get("messages", [])
                # A step of the graph finished: the sandbox's work in that reply is over ("Ran code in the sandbox").
                progress.reply_done()
                sandbox = None
                shown = present(turn, [], ctx.caller.is_staff, live=True, folder=ctx.project.folder if ctx.project else None)
                steps = shown[-1].get("steps", []) if shown else []
                show()

    async def _sandbox_alive(self, thread_id: str) -> bool:
        """This chat still has a live sandbox from an earlier question (then it's reopened, not set up)."""
        try:
            state = await self.graph.aget_state(self._cfg(thread_id))
            container, expires = container_of(state.values.get("messages", []) if state and state.values else [])
        except Exception:
            return False
        # The same rule the graph uses to send the container back (builder.answer).
        return bool(container) and (expires is None or expires > datetime.now(UTC) + timedelta(minutes=5))

    @traced(what="run the graph (or resume it) for this chat; streams when emit is given")
    async def _run(self, caller: Caller, thread_id: str, payload: Any, emit: Emit | None = None, message_id: str | None = None) -> None:
        try:
            ctx = await self._ctx(caller, thread_id, message_id)
            if emit:
                ctx.stop = self._stops.get(thread_id)
                await self._stream(ctx, payload, emit)
            else:
                await self.graph.ainvoke(payload, self._cfg(thread_id), context=ctx)
        except GraphRecursionError:
            log.warning("chat %s stopped after too many steps", thread_id)
            await self._close_open_calls(thread_id, "Not run: stopped after too many steps.",
                                         "I couldn't finish all of this in one go. Write \"continue\" and I'll carry on from here.")
        except Stopped as stopped:
            log.info("chat %s stopped by the person", thread_id)
            await self._keep_stopped(thread_id, payload, stopped.said)
        except anthropic.APIError as error:
            failed = model_failure(error)
            if failed.code == "too_long":
                await self._take_back(thread_id, message_id)
            raise failed from error
        finally:
            self._stops.pop(thread_id, None)
            await self.store.touch(thread_id)

    async def _replaced(self, caller: Caller, thread_id: str, gone: list[Any], title: str | None) -> None:
        """After an edited question took the place of these messages: their bookmarks and images go too, and a new first
        question renames the chat."""
        ids = {m.id for m in gone}
        marks = (await self._own(caller, thread_id))["marks"]
        changes: dict[str, Any] = {"marks": kept} if (kept := [m for m in marks if m["id"] not in ids]) != marks else {}
        if title:
            changes["title"] = title
        if changes:
            await self.store.update_thread(thread_id, **changes)
        await images.forget([f for m in gone if isinstance(m, HumanMessage) for f in m.additional_kwargs.get("fileIds", [])])

    async def _take_back(self, thread_id: str, message_id: str | None) -> list[Any]:
        """Removes a question and what came after it. Also for one too long for the model: every later one would fail too."""
        messages = (await self.graph.aget_state(self._cfg(thread_id))).values.get("messages", [])
        at = next((i for i, m in enumerate(messages) if message_id and m.id == message_id), None)
        if at is not None:
            await self.graph.aupdate_state(self._cfg(thread_id), {"messages": [RemoveMessage(id=m.id) for m in messages[at:]], "halt": True},
                                           as_node="tools")
        return messages[at:] if at is not None else []

    @traced(what="after Stop: the question and the words so far stay in the chat, and open calls are answered")
    async def _keep_stopped(self, thread_id: str, payload: Any, said: str) -> None:
        for status in ("pending", "running"):  # a card that was about to show, or a picture being made
            await self.store.move(thread_id, status, "cancelled", STOPPED)
        state = await self.graph.aget_state(self._cfg(thread_id))
        messages = state.values.get("messages", []) if state.values else []
        last = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        if last and _delta(last.content)[0].strip() == said.strip():
            said = ""  # that reply was finished and is saved already
        # The question again, in case it wasn't saved yet (by its id, so it's never there twice).
        asked = payload["messages"] if isinstance(payload, dict) else []
        await self._close_open_calls(thread_id, STOPPED, f"{said.strip()}\n\n_Stopped._".strip(), first=asked, force=True)

    @traced
    async def _close_open_calls(self, thread_id: str, note: str, reply: str | None = None, first: list[Any] | None = None,
                                force: bool = False) -> None:
        """Answer tool calls left without results (a step limit, an error mid-way) so the history stays valid."""
        state = await self.graph.aget_state(self._cfg(thread_id))
        if state.interrupts and not force:
            return
        messages = state.values.get("messages", [])
        answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
        last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        open_ids = [c["id"] for c in (last_ai.tool_calls if last_ai else []) if c["id"] not in answered]
        update: list[Any] = [*(first or []), *(ToolMessage(content=note, tool_call_id=i, status="error") for i in open_ids)]
        if reply:
            update.append(AIMessage(content=reply))
        if update:
            await self.graph.aupdate_state(self._cfg(thread_id), {"messages": update, "halt": True}, as_node="tools")

    # ---------------------------------------------------------------- reading

    @traced(what="the person's allowance and whether Kohda is set up")
    async def status(self, caller: Caller) -> dict:
        rules, _ = await current(self.store, caller)
        return {"enabled": bool(settings().anthropic_api_key), "name": agent().name,
                "dailyLimit": rules.limit("messagesPerDay") or 0,  # 0 = no limit
                "usedToday": await self.store.questions_today(caller.id)}

    @traced(what="the person's chats, newest first")
    async def list_threads(self, caller: Caller, archived: bool = False) -> list[dict]:
        return [self.summary(r) for r in await self.store.list_threads(caller.id, archived)]

    @traced(what="one chat as the app shows it: messages, steps, buttons, pending changes")
    async def thread(self, caller: Caller, thread_id: str) -> dict:
        row = await self._own(caller, thread_id)
        state = await self.graph.aget_state(self._cfg(thread_id))
        actions = await self.store.thread_actions(thread_id)
        project = await projects.for_thread(caller, thread_id)
        mine = None if project else await projects.own(caller)
        with_agent = await agents.of_thread(agents.person(caller), thread_id)
        messages = present(state.values.get("messages", []), actions, caller.is_staff, folder=await panels.folder(caller))
        marked = {m["id"] for m in row["marks"]}
        for m in messages:
            if m["role"] == "assistant" and m.get("id") in marked:
                m["bookmarked"] = True
        return {
            **self.summary(row),
            "project": {"id": project.id, "name": project.name, "repo": project.repo_full_name} if project else None,
            "agent": {"id": with_agent[0].id, "name": with_agent[0].name, "removed": not with_agent[1]} if with_agent else None,
            "codingProjectId": (project or mine).id if project or mine else None,  # whose coding tasks the live cards show
            "messages": messages,
            "pending": [
                {"id": a["id"], "label": skill_title(a["skill"]), "summary": a["summary"], "fields": a["body"]["card"] if a["path"] == agents_chat.ACTION else fields_of(a["body"].get("body") if a["path"] == panels.ACTION else a["body"]),
                 # an app call from the chat panel: the app's page runs it; reads (auto) without a Confirm card
                 **({"browser": a["body"], "auto": a["method"] == "GET" or bool(a["body"].get("auto"))} if a["path"] == panels.ACTION else {})}
                for a in actions if a["status"] == "pending"
            ],
        }

    # ---------------------------------------------------------------- asking and deciding

    @traced(what="checks and limits, then the question (time, who, notes, attachments, knowledge) → the graph → the chat")
    async def ask(self, caller: Caller, text: str, thread_id: str | None, attachments: list[dict] | None = None,
                  emit: Emit | None = None, project_id: str | None = None, agent_id: str | None = None,
                  context: str | None = None, edit_id: str | None = None) -> dict:
        """`context`: what the question is about, as the model reads it but not as the person's words (a Slack thread).
        `edit_id`: the question this one replaces: it and everything after it leave the chat, its files stay with it."""
        s = settings()
        text = text.strip()
        if not text:
            raise KohdaError(400, "bad_request", "Type a question first.")
        if not s.anthropic_api_key:
            raise KohdaError(503, "assistant_off", f"{agent().name} isn't set up yet (no Anthropic key).")
        project = None
        if panels.is_panel(caller):
            project_id = caller.panel_project  # a panel's chats are always about its app
        if project_id and not thread_id:  # a new chat about a project (an existing chat keeps the project it started with)
            project = await projects.find(caller, project_id)
            if not project:
                raise KohdaError(404, "not_found", "No such project in this workspace.")
        agent_picked = None
        if agent_id and not thread_id:  # a new chat with an agent (an existing chat keeps the one it started with)
            if caller.channel != "panel" and (project or caller.channel != "web"):
                raise KohdaError(400, "bad_request", "Agents work in normal chats, not in a project's.")
            agent_picked = await agents.find(agents.person(caller), agent_id)
        rules, _ = await current(self.store, caller)
        daily = rules.limit("messagesPerDay")
        if daily and await self.store.questions_today(caller.id) >= daily:
            raise KohdaError(429, "daily_limit", f"You've reached today's limit of {daily} question{'s' if daily > 1 else ''}. Try again tomorrow.")

        edited: HumanMessage | None = None
        before: list[Any] = []  # the chat up to this question
        if edit_id and not thread_id:
            raise KohdaError(400, "bad_request", "Say which chat the edited message is in.")
        if thread_id:
            row = await self._own(caller, thread_id)
            await self._agent_here(caller, thread_id)
            state = await self.graph.aget_state(self._cfg(thread_id))
            before = state.values.get("messages", [])
            if edit_id:
                if thread_id in self._stops:
                    raise KohdaError(409, "answering", "Kohda is still answering in this chat. Stop it first, then edit.")
                at = next((i for i, m in enumerate(before) if isinstance(m, HumanMessage) and m.id == edit_id), None)
                if at is None:
                    raise KohdaError(404, "not_found", "That message isn't in this chat any more.")
                edited, before = before[at], before[:at]
                attachments = [a for a in attached_to(edited) if a.get("id")]
            asked = sum(1 for m in before if isinstance(m, HumanMessage))
            full = rules.limit("messagesPerChat")
            if full and asked >= full:
                raise KohdaError(409, "thread_full", "This conversation is full. Start a new chat.")
            log.info("ask: chat %s, question %d", thread_id, asked + 1)
            if row["archived_at"]:  # writing in an archived chat brings it back
                await self.store.update_thread(thread_id, archived_at=None)
            if edited:
                pass  # what was waiting after it goes away with it, below
            elif state.interrupts:
                log.info("ask: a change was waiting for Confirm; it expires")
                # A change was waiting for Confirm and they asked something else: it doesn't happen.
                await self.store.move(thread_id, "pending", "expired", "Not confirmed: asked something else instead.")
                await self._run(caller, thread_id, Command(resume={"decision": "expire"}))
            else:
                await self._close_open_calls(thread_id, "Not run: the conversation moved on.")
        else:
            chats = rules.limit("chatsPerDay")
            if chats and await self.store.chats_today(caller.id) >= chats:
                raise KohdaError(429, "chat_limit", f"You've started today's limit of {chats} new chat{'s' if chats > 1 else ''}. Go on in one you already have, or try again tomorrow.")
            thread_id = await self.store.create_thread(caller, short_title(text))
            log.info("ask: new chat %s%s", thread_id, f" about project {project.id}" if project else "")
            if project:
                await projects.repo().link_thread(thread_id, project.id)  # type: ignore[union-attr]
            if agent_picked:
                await agents.repo().link_thread(thread_id, agent_picked.id)

        await self.store.add_usage(thread_id, caller, None, 1, {})
        if panels.is_panel(caller) and project:
            await panels.repo().count(project.id, caller.id.partition(":")[2], messages=1, chats=1)
        elif panels.is_panel(caller):
            await panels.repo().count(caller.panel_project, caller.id.partition(":")[2], messages=1)
        app = await panels.folder(caller)
        zone = (app.agent if app else agent()).timezone
        when = datetime.now(ZoneInfo(zone)).strftime("%a %b %-d %Y, %-I:%M %p")
        place = zone.rsplit("/", 1)[-1].replace("_", " ")
        # Said again only when it changed since it was last said in this chat (it stays in the history).
        said = said_before(before if edited else (await self.graph.aget_state(self._cfg(thread_id))).values.get("messages", []))
        r = rag_runtime.rag()
        qid = f"q{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        if caller.guarded:
            memory = ""  # others read the answer: no notes and no chat titles (not even looked up)
        elif r and rag_settings().memory_enabled:
            # Notes come from ai.memories (only those related to the question).
            memory = with_recent(await r.memory_block(caller, text, NOTES_MARK), await self.store.list_threads(caller.id), thread_id)
        else:
            memory = memory_note(await self.store.notes(caller.id), await self.store.list_threads(caller.id), thread_id)
        if not memory and said.get(NOTES_MARK, NO_NOTES) != NO_NOTES:
            memory = NO_NOTES
        known = [block for mark, block in ((MARK, await about_person(caller)), (NOTES_MARK, memory)) if block and block != said.get(mark)]
        if emit:
            self._stops[thread_id] = asyncio.Event()
            emit({"type": "start", "threadId": thread_id})
            if any(images.is_image(a) for a in attachments or []):
                emit({"type": "steps", "steps": [LOOKING]})
            if any(files.kind(a) for a in attachments or []):
                emit({"type": "steps", "steps": [READING_FILE]})
        pictures, shown = await images.look(caller, attachments or [])
        documents = await files.read(caller, attachments or [])
        found = None
        if r:
            if emit and rag_settings().auto_retrieve and needs_knowledge(text[:4000]):
                emit({"type": "steps", "steps": [SEARCHING_KNOWLEDGE]})
            found = await r.auto_context(caller, text, thread_id, qid, agent().app)
            log.info("ask: knowledge %s", f"{len(found.hits)} passage(s) added" if found else "not needed or nothing found")
            if found and rag_settings().track_usage:
                await self.store.add_usage(thread_id, caller, None, 0, {"embedding_tokens": found.embedding_tokens,
                                                                        "rerank_tokens": found.rerank_tokens, "retrievals": 1})
        question = HumanMessage(
            id=qid,
            content=[
                {"type": "text", "text": f"[{when} {place} time. Asked by {caller.name} ({caller.role}, {caller.email}).]"},
                *({"type": "text", "text": block} for block in known),
                *([{"type": "text", "text": attachment_note(attachments)}] if attachments else []),
                *([{"type": "text", "text": found.context}] if found else []),
                *([{"type": "text", "text": context}] if context else []),
                *pictures,
                *documents,
                {"type": "text", "text": text},
            ],
            # Shown on the person's chat bubble (images by their upload id); the model reads the note above.
            # fileIds: the images handed to Claude, deleted from Anthropic with the chat.
            additional_kwargs={"attachments": [{"name": a["name"], "mimeType": a["mimeType"], **({"id": a["id"]} if images.is_image(a) else {})}
                                               for a in attachments or []],
                               **({"fileIds": list(shown.values())} if shown else {}),
                               **({"ragSources": found.sources()} if found else {})},
        )
        log.info("ask: running the graph (%d attachment(s), notes %s)", len(attachments or []), "yes" if memory and memory != NO_NOTES else "no")
        gone: list[Any] = []
        if edited:
            await self.store.move(thread_id, "pending", "expired", "Not confirmed: the message was edited instead.")
            gone = await self._take_back(thread_id, edited.id)
        try:
            await self._run(caller, thread_id, {"messages": [question]}, emit, message_id=qid)
        except KohdaError as failed:
            if gone and failed.code == "too_long":  # the new words didn't fit: the chat stays as it was
                await self.graph.aupdate_state(self._cfg(thread_id), {"messages": gone, "halt": True}, as_node="tools")
                gone = []
            raise
        finally:
            if gone:
                await self._replaced(caller, thread_id, gone, short_title(text) if not before else None)
        return await self.thread(caller, thread_id)

    @traced(what="claim the waiting change(s) (pending → running) and resume the graph with 'confirm'")
    async def confirm(self, caller: Caller, thread_id: str, emit: Emit | None = None, results: dict | None = None) -> dict:
        await self._own(caller, thread_id)
        await self._agent_here(caller, thread_id)
        claimed = await self.store.move(thread_id, "pending", "running")
        log.info("confirm: chat %s, %d change(s) to run", thread_id, len(claimed))
        if not claimed:
            raise KohdaError(409, "nothing_pending", "Nothing is waiting for your confirmation.")
        if emit:
            self._stops[thread_id] = asyncio.Event()
            emit({"type": "start", "threadId": thread_id})
        await self._run(caller, thread_id, Command(resume={"decision": "confirm", "browser": results or {}}), emit)
        forget_about(caller)
        return await self.thread(caller, thread_id)

    @traced(what="stop the streamed answer running in this chat")
    async def stop(self, caller: Caller, thread_id: str) -> dict:
        await self._own(caller, thread_id)
        running = self._stops.get(thread_id)
        if running:
            running.set()
        return {"stopping": bool(running)}

    @traced(what="drop the waiting change(s) and resume the graph with 'cancel'")
    async def cancel(self, caller: Caller, thread_id: str) -> dict:
        await self._own(caller, thread_id)
        if await self.store.move(thread_id, "pending", "cancelled", "Cancelled by the person."):
            log.info("cancel: chat %s", thread_id)
            await self._run(caller, thread_id, Command(resume={"decision": "cancel"}))
        return await self.thread(caller, thread_id)

    @traced(what="delete the chat: its graph state, images, summary and rows")
    async def delete(self, caller: Caller, thread_id: str, checkpointer: Any) -> dict:
        await self._own(caller, thread_id)
        await self.store.move(thread_id, "pending", "cancelled", "Chat deleted before it was confirmed.")
        messages = (await self.graph.aget_state(self._cfg(thread_id))).values.get("messages", [])
        await images.forget([f for m in messages if isinstance(m, HumanMessage) for f in m.additional_kwargs.get("fileIds", [])]
                            + chat_file_ids(messages))  # and the sandbox's files, if still there
        await checkpointer.adelete_thread(thread_id)
        if (r := rag_runtime.rag()) is not None:
            await r.summaries.delete(thread_id)
        await self.store.delete_thread(thread_id)
        return {"deleted": True}


def short_title(text: str) -> str:
    one = " ".join(text.split())
    return one if len(one) <= 80 else one[:77].rstrip() + "…"
