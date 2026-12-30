"""An agent: saved instructions, the tools it may use, and who can use it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from kohda.cloud.connections import LABELS

MAX_NAME, MAX_USE_FOR, MAX_INSTRUCTIONS = 60, 200, 8000
MAX_PRIVATE, MAX_SHARED = 30, 100  # per person, per workspace

# What an agent may be allowed, with the names people see. Buttons, notes and Connect are always there. Supabase and
# Firebase only ever serve a project's Database card.
TOOLS: dict[str, str] = {"web": "Web", "files": "Files and code sandbox", "images": "Images",
                         **{app: label for app, label in LABELS.items() if app not in ("supabase", "firebase")}}


def tool_names(tools: tuple[str, ...]) -> str:
    return ", ".join(TOOLS[t] for t in tools if t in TOOLS) or "Nothing extra"


@dataclass(frozen=True)
class Draft:
    """What a person writes: everything a version keeps."""

    name: str
    use_for: str
    instructions: str
    tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class Agent:
    id: str
    workspace_id: str
    created_by: str | None
    creator: str  # their name, "" when their account is gone
    draft: Draft
    shared: bool
    version: int
    created_at: datetime
    updated_at: datetime
    project_id: str | None = None  # an app's own agent (made in its chat panel); None = the workspace's

    @property
    def name(self) -> str:
        return self.draft.name


@dataclass(frozen=True)
class Version:
    version: int
    draft: Draft
    saved_by: str
    created_at: datetime
