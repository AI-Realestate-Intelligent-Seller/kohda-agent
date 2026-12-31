"""What the graph carries: State (saved in the checkpoints) and Ctx (per request, never saved)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from langgraph.managed import RemainingSteps

from kohda.core.caller import Caller
from kohda.storage.store import Store


@dataclass
class Ctx:
    """Per-request context: never stored in the checkpoints (it carries the person's session headers)."""

    caller: Caller
    store: Store
    thread_id: str
    model_name: str | None = None
    searches: int = 0  # web searches allowed for this question; 0 = web search is off
    fetches: int = 0  # pages Kohda may read for this question; 0 = web fetch is off
    sites: tuple[str, list[str]] = field(default_factory=lambda: ("any", []))  # ("only" | "block", domains)
    sandbox: bool = False  # code execution (an Anthropic container) is on for this question
    images: bool = False  # the make_image tool is offered (standalone Kohda with an image key; workspace switch on)
    # Standalone Kohda: the person's connected apps, each with its accounts, the default first ("gmail": ("ann@…", …)).
    connected: dict[str, tuple[str, ...]] = field(default_factory=dict)
    can_connect: frozenset[str] = frozenset()  # the ones this Kohda can connect (connect_account is offered)
    message_id: str | None = None  # the question being answered (RAG logs and memory sources)
    # Stop (chat/service.stop): set when the person tapped it. `locked`: a change is running, so it's finished first,
    # never cut off half-way.
    stop: asyncio.Event | None = None
    locked: bool = False
    agents: Any = None  # standalone Kohda: the agents this question may use (agents/chat.Brief); None = not in this chat
    project: Any = None  # standalone Kohda: a project chat's ProjectBrief (projects/service.py): its prompt and code tools


def _union(old: list[str], new: list[str]) -> list[str]:
    return old + [n for n in new if n not in old]


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    skills: Annotated[list[str], _union]
    halt: bool
    remaining_steps: RemainingSteps  # LangGraph's own count, never saved
