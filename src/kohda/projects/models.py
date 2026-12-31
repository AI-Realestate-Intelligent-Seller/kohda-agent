"""What a project is made of: the project, its runs (with their steps) and the profiles they write.

The profile is pydantic (it is validated when Claude writes it and when it is read back from the database); the rest
are plain dataclasses, like cloud/models.py."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

RunStatus = Literal["queued", "running", "needs_review", "failed", "cancelled", "interrupted"]
ACTIVE: tuple[RunStatus, ...] = ("queued", "running")
StepName = Literal["access", "download", "map", "read", "profile", "index"]
STEPS: tuple[StepName, ...] = ("access", "download", "map", "read", "profile", "index")
STEP_TITLES: dict[str, str] = {"access": "Access", "download": "Download", "map": "Map", "read": "Read",
                               "profile": "Profile", "index": "Index"}
StepState = Literal["pending", "running", "done", "failed", "skipped"]
Source = Literal["found", "inferred"]  # found by Kohda's own code, or inferred by Claude from the files
ProjectStatus = Literal["onboarding", "draft", "review", "ready", "failed"]


@dataclass(frozen=True)
class Project:
    id: str
    workspace_id: str
    name: str
    repo_full_name: str
    repo_id: int | None
    private: bool
    branch: str
    latest_profile_id: str | None
    approved_profile_id: str | None
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    linked: list[dict] = field(default_factory=list)  # the project's other repositories: [{repo, branch, private}]
    colours: dict | None = None  # the newest scan's Colours, saved before the profile is written
    kind: Literal["repo", "app"] = "repo"  # app = no repository: the app sends its own description (app_pack.py)
    app_url: str = ""
    pack_hash: str = ""
    pack_at: datetime | None = None

    @property
    def repos(self) -> list[tuple[str, str]]:
        """Every repository of the project, the main one first: [(owner/name, branch)]."""
        main = [(self.repo_full_name, self.branch)] if self.repo_full_name else []
        return [*main, *[(r["repo"], r["branch"]) for r in self.linked]]


@dataclass
class Step:
    name: StepName
    state: StepState = "pending"
    detail: str = ""
    started_at: str | None = None
    finished_at: str | None = None

    def as_json(self) -> dict:
        return {"name": self.name, "state": self.state, "detail": self.detail, "startedAt": self.started_at,
                "finishedAt": self.finished_at}

    @classmethod
    def from_json(cls, data: dict) -> Step:
        return cls(name=data["name"], state=data.get("state", "pending"), detail=data.get("detail", ""),
                   started_at=data.get("startedAt"), finished_at=data.get("finishedAt"))


@dataclass
class Run:
    id: str
    project_id: str
    started_by: str | None
    branch: str
    status: RunStatus
    steps: list[Step]
    created_at: datetime
    commit_sha: str | None = None
    stats: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    model_calls: int = 0
    error: str | None = None
    finished_at: datetime | None = None

    @property
    def active(self) -> bool:
        return self.status in ACTIVE


def fresh_steps() -> list[Step]:
    return [Step(name=n) for n in STEPS]


# ---------------------------------------------------------------- the profile


class Endpoint(BaseModel):
    method: str
    path: str
    summary: str = ""
    change: bool = False  # changes data (anything but a read)
    inputs: str = ""  # what it takes, in a line
    file: str = ""
    line: int | None = None
    source: Source = "found"
    framework: str = ""
    blocked: bool = False  # never offered to the chat panel (destructive, admin-only, internal)
    roles: list[str] = Field(default_factory=list)  # the app's roles allowed to call it ([] = anyone signed in)

    @property
    def key(self) -> str:
        return f"{self.method.upper()} {self.path}"


class Entity(BaseModel):
    name: str
    summary: str = ""
    fields: list[str] = Field(default_factory=list)
    file: str = ""
    line: int | None = None
    source: Source = "found"


class Page(BaseModel):
    route: str
    summary: str = ""
    file: str = ""
    line: int | None = None
    source: Source = "found"


class Feature(BaseModel):
    title: str
    summary: str = ""


class Domain(BaseModel):
    label: str = ""
    confidence: Literal["low", "medium", "high"] = "low"
    why: str = ""


class SkillFile(BaseModel):
    """A skill in the agent folder's format (skills/<name>.md): front matter + body."""

    name: str
    title: str
    description: str = ""
    endpoints: list[str] = Field(default_factory=list)  # "GET /tasks"
    body: str = ""
    staff_only: bool = False
    private: bool = False


class Colours(BaseModel):
    found: bool = False
    light: dict[str, str] = Field(default_factory=dict)
    dark: dict[str, str] = Field(default_factory=dict)
    font: str = ""
    note: str = ""


class StackInfo(BaseModel):
    languages: list[dict] = Field(default_factory=list)  # [{name, files, share}]
    frameworks: list[str] = Field(default_factory=list)
    manifests: list[str] = Field(default_factory=list)
    entry_points: list[str] = Field(default_factory=list)
    folders: list[dict] = Field(default_factory=list)  # [{path, files}]


class Profile(BaseModel):
    """What onboarding learned about the app. `version` changes when this shape does."""

    version: int = 1
    name: str = ""
    summary: str = ""
    domain: Domain = Field(default_factory=Domain)
    audience: str = ""
    features: list[Feature] = Field(default_factory=list)
    stack: StackInfo = Field(default_factory=StackInfo)
    endpoints: list[Endpoint] = Field(default_factory=list)
    entities: list[Entity] = Field(default_factory=list)
    pages: list[Page] = Field(default_factory=list)
    agent_md: str = ""
    skills: list[SkillFile] = Field(default_factory=list)
    blocked_paths: list[str] = Field(default_factory=list)
    prompt_ideas: list[str] = Field(default_factory=list)
    colours: Colours = Field(default_factory=Colours)
    website: bool = False  # a public website: no data of its own, no sign-in (projects/website.py)
    read_partly: bool = False  # Claude didn't read every file it would have liked to (see notes)
    notes: list[str] = Field(default_factory=list)


class Edits(BaseModel):
    """The owner's changes on top of a profile. Anything left None keeps what onboarding wrote."""

    summary: str | None = None
    domain: str | None = None
    prompt_ideas: list[str] | None = None
    skills: list[SkillFile] | None = None
    website: bool | None = None
    endpoint_switches: dict[str, bool] = Field(default_factory=dict)  # "POST /tasks" -> on/off for the chat panel
    allow_deletes: bool = False  # the owner allows deletes, and blocked endpoints may then be switched on too


@dataclass(frozen=True)
class StoredProfile:
    id: str
    project_id: str
    run_id: str | None
    commit_sha: str | None
    profile: Profile
    edits: Edits
    created_at: datetime
    edited_at: datetime | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None

    def effective(self) -> Profile:
        """The profile with the owner's edits applied."""
        p = self.profile.model_copy(deep=True)
        e = self.edits
        if e.summary is not None:
            p.summary = e.summary
        if e.domain is not None:
            p.domain = Domain(label=e.domain, confidence="high", why="Set by the owner.")
        if e.prompt_ideas is not None:
            p.prompt_ideas = e.prompt_ideas
        if e.skills is not None:
            p.skills = e.skills
        if e.website is not None:
            p.website = e.website
        return p

    def switches(self) -> dict[str, bool]:
        """Each endpoint on or off for the chat panel. Reads and changes start on (each change still needs Confirm and runs
        with the person's own sign-in, so the app's own checks apply). Deletes and blocked endpoints stay off unless
        the owner allows deletes: then deletes start on, and blocked ones go on only when the owner switches them on.
        The owner's choice wins."""
        out = {}
        sw, risky_ok = self.edits.endpoint_switches, self.edits.allow_deletes
        for ep in self.profile.endpoints:
            if ep.blocked:
                out[ep.key] = risky_ok and sw.get(ep.key, False)
            elif ep.method == "DELETE":
                out[ep.key] = risky_ok and sw.get(ep.key, True)
            else:
                out[ep.key] = sw.get(ep.key, True)
        return out


@dataclass(frozen=True)
class FileRow:
    path: str
    language: str
    size: int
    lines: int
    content: str


@dataclass(frozen=True)
class Chunk:
    path: str
    start_line: int
    end_line: int
    kind: Literal["code", "doc", "config"]
    symbol: str
    terms: str  # the words to index: the text plus identifiers split into their words


@dataclass(frozen=True)
class Hit:
    path: str
    start_line: int
    end_line: int
    symbol: str
    score: float
