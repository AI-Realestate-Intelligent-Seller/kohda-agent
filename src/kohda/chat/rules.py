"""What an admin can change about Kohda without a deploy (admin panel › Kohda › Settings): how much each person can use
it, web search, reading web pages (web fetch), which sites those may use, and the sandbox (running code). One saved row; until someone saves it, the KOHDA_* environment settings apply."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.trace import traced
from kohda.storage.store import Store

Cap = Annotated[int, Field(ge=1, le=10_000)] | None
"""None = no limit."""

DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def _domain(value: str) -> str:
    if not DOMAIN.match(value):
        raise ValueError(f"{value!r} isn't a site name like zillow.com (no https://, paths or *; it covers its subdomains).")
    return value


Domain = Annotated[str, AfterValidator(_domain)]


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    limitsOn: bool  # noqa: N815 - the admin page's names
    messagesPerDay: Cap = None  # noqa: N815 - "day" is a rolling 24 hours
    chatsPerDay: Cap = None  # noqa: N815 - new chats started
    messagesPerChat: Cap = None  # noqa: N815
    webSearch: bool  # noqa: N815
    searchesPerQuestion: int = Field(default=3, ge=1, le=10)  # noqa: N815
    searchesPerDay: Cap = None  # noqa: N815 - per person
    webFetch: bool = False  # noqa: N815 - read whole pages (links the person gave, or the search found)
    fetchesPerQuestion: int = Field(default=3, ge=1, le=10)  # noqa: N815
    sitesMode: Literal["any", "only", "block"] = "any"  # noqa: N815 - for search and fetch alike
    sites: list[Domain] = Field(default_factory=list, max_length=100)
    sandbox: bool = False  # Claude may run code in a short-lived Anthropic container and hand over the files it makes
    images: bool = True  # standalone Kohda: make and edit images (OpenAI / Gemini), each after Confirm

    @model_validator(mode="after")
    def _sites(self) -> Rules:
        if self.sitesMode != "any" and not self.sites:
            raise ValueError("List at least one site, or allow any site.")
        if len(set(self.sites)) != len(self.sites):
            raise ValueError("A site is listed twice.")
        return self

    def limit(self, name: str) -> int | None:
        return getattr(self, name) if self.limitsOn else None


def from_environment() -> Rules:
    s = settings()
    return Rules(limitsOn=bool(s.daily_limit or s.max_questions), messagesPerDay=s.daily_limit or None,
                 messagesPerChat=s.max_questions or None, webSearch=s.web_search, webFetch=s.web_fetch,
                 sandbox=s.sandbox)


# Standalone Kohda (cloud mode) sets this: each workspace's own settings, over the defaults (cloud/settings.py).
WorkspaceRules = Callable[[Caller], Awaitable[dict | None]]
_for_workspace: WorkspaceRules | None = None


def use_workspace_rules(fn: WorkspaceRules | None) -> None:
    global _for_workspace
    _for_workspace = fn


@traced
async def current(store: Store, caller: Caller | None = None) -> tuple[Rules, dict | None]:
    """The rules in force for this caller, and the saved row ({data, updated_by, updated_at}) if an admin has saved
    them. In cloud mode the caller's workspace settings come last and win."""
    rules = from_environment()
    saved = await store.saved_rules()
    if saved:
        known = {k: v for k, v in saved["data"].items() if k in Rules.model_fields}
        rules = Rules(**{**rules.model_dump(), **known})
    if _for_workspace and caller:
        mine = await _for_workspace(caller)
        if mine is not None:
            rules = Rules(**{**rules.model_dump(), **mine})
    return rules, saved
