"""The Claude model Kohda answers with, and what an Anthropic failure means for the person asking."""

from __future__ import annotations

import logging
import re

import anthropic
from langchain_anthropic import ChatAnthropic

from kohda.agent_folder.skills import agent
from kohda.core.config import settings
from kohda.core.errors import KohdaError


def make_model() -> ChatAnthropic:
    s = settings()
    return ChatAnthropic(
        model=s.model,
        api_key=s.anthropic_api_key or "missing",
        max_tokens=s.max_tokens,
        output_config={"effort": s.effort},
        # Claude's thinking is tied to the instructions and tools it was written under, and is refused (400) when they
        # differ. A saved chat meets new ones every time Kohda's skills or prompt are updated, so there the old thinking
        # is dropped instead. Within one version chats only ever grow at the end, so nothing is dropped
        # (test_requests_only_append). adaptive is already the default.
        thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
        betas=["thinking-binding-controls-2026-08-01"],
        max_retries=2,
    )


TOO_LONG = re.compile(r"prompt is too long|request.{0,20}too large|exceeds?.{0,40}(context|maximum.{0,20}tokens)", re.I)


def model_failure(error: Exception) -> KohdaError:
    name = agent().name
    reason = str(error)[:500]
    status = getattr(error, "status_code", None)
    logging.getLogger("kohda").warning("Anthropic refused (%s): %s", status, reason)
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return KohdaError(503, "assistant_key", f"{name}'s Anthropic key was rejected. Check KOHDA_ANTHROPIC_API_KEY.")
    if status == 413 or (isinstance(error, anthropic.BadRequestError) and TOO_LONG.search(reason)):
        return KohdaError(413, "too_long", f"That's more than {name} can read at once, together with this chat. Send it in parts, attach it as a "
                          "file, or start a new chat.")
    if isinstance(error, anthropic.RateLimitError):
        return KohdaError(429, "rate_limited", f"{name} is busy right now. Try again in a minute.")
    if isinstance(error, anthropic.BadRequestError) and re.search(r"credit|billing|balance", reason, re.I):
        return KohdaError(503, "assistant_credit", f"{name}'s Anthropic account is out of credit.")
    return KohdaError(502, "assistant_failed", f"{name} couldn't answer just now. Try again.",
                      {"anthropicStatus": status, "reason": reason})
