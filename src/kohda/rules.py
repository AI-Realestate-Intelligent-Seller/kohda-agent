"""What an admin can change about Kohda without a deploy (admin panel › Kohda › Settings): how much each person can use
it, and web search. One saved row; until someone saves it, the KOHDA_* environment settings apply."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .config import settings
from .store import Store

Cap = Annotated[int, Field(ge=1, le=10_000)] | None
"""None = no limit."""


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    limitsOn: bool  # noqa: N815 - the admin page's names
    messagesPerDay: Cap = None  # noqa: N815 - "day" is a rolling 24 hours
    chatsPerDay: Cap = None  # noqa: N815 - new chats started
    messagesPerChat: Cap = None  # noqa: N815
    webSearch: bool  # noqa: N815
    searchesPerQuestion: int = Field(default=3, ge=1, le=10)  # noqa: N815
    searchesPerDay: Cap = None  # noqa: N815 - per person

    def limit(self, name: str) -> int | None:
        return getattr(self, name) if self.limitsOn else None


def from_environment() -> Rules:
    s = settings()
    return Rules(limitsOn=bool(s.daily_limit or s.max_questions), messagesPerDay=s.daily_limit or None,
                 messagesPerChat=s.max_questions or None, webSearch=s.web_search)


async def current(store: Store) -> tuple[Rules, dict | None]:
    """The rules in force, and the saved row ({data, updated_by, updated_at}) if an admin has saved them."""
    defaults = from_environment()
    saved = await store.saved_rules()
    if not saved:
        return defaults, None
    known = {k: v for k, v in saved["data"].items() if k in Rules.model_fields}
    return Rules(**{**defaults.model_dump(), **known}), saved
