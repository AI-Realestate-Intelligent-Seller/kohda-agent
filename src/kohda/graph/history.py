"""Reading a chat's messages: where the current question starts, whether this turn has said
anything yet, its knowledge searches so far, and the tokens a reply used."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage


def last_question(messages: list[AnyMessage]) -> int:
    return max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)


def has_words(content: Any) -> bool:
    if isinstance(content, str):
        return bool(content.strip())
    return any(isinstance(b, dict) and b.get("type") == "text" and (b.get("text") or "").strip() for b in content)


def answered(messages: list[AnyMessage]) -> bool:
    """Whether this turn's replies (since the question) already say something in words, or were already asked to once
    (a model that still doesn't isn't asked again: no loop)."""
    turn = messages[last_question(messages) + 1:]
    return any((isinstance(m, AIMessage) and has_words(m.content)) or (isinstance(m, ToolMessage) and m.content == NO_WORDS) for m in turn)


NO_WORDS = ("Shown, but your reply has no words yet. Now write the answer itself in a sentence or two (the number, names or "
            "result, or plainly that you can't); it appears above the buttons. Don't call show_buttons again.")


def tokens_of(message: AIMessage) -> dict[str, int]:
    """LangChain's input_tokens includes cache reads and writes; split them back out (uncached input, as billed)."""
    u = message.usage_metadata or {}
    details = u.get("input_token_details") or {}
    read = int(details.get("cache_read") or 0)
    write = int(details.get("cache_creation") or 0) or int(details.get("ephemeral_5m_input_tokens") or 0) + int(
        details.get("ephemeral_1h_input_tokens") or 0
    )
    return {"input": max(int(u.get("input_tokens") or 0) - read - write, 0), "output": int(u.get("output_tokens") or 0),
            "cache_read": read, "cache_write": write}


def turn_searches(messages: list[AnyMessage]) -> tuple[list[str], int]:
    """This question's knowledge searches so far (their keys, to stop repeats and bound them) and how many sources were
    numbered already (auto reference material + earlier searches), so [S…] numbers never clash within a question."""
    asked = last_question(messages)
    q = messages[asked] if messages and isinstance(messages[asked], HumanMessage) else None
    numbered = len(q.additional_kwargs.get("ragSources", [])) if q is not None else 0
    keys: list[str] = []
    for m in messages[asked + 1:]:
        if isinstance(m, ToolMessage) and isinstance(m.artifact, dict) and "key" in m.artifact:
            keys.append(m.artifact["key"])
            numbered += int(m.artifact.get("count", 0))
    return keys, numbered
