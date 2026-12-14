"""The agent folder (KOHDA_AGENT_DIR): who the assistant is, and what it may do in each area of the app.

    agents/<business>/AGENT.md       front matter: name, app, timezone, location, api, roles, blocked. Body: the persona.
    agents/<business>/skills/*.md    one file per area of the app

A skill file is Markdown with YAML front matter:

    ---
    name: listings                 # what the model passes to load_skill
    title: Listings                # shown to people ("Checked Listings")
    description: One line: when to load this skill.
    staff_only: false              # true = only the roles under roles.staff see it
    endpoints:                     # the only API calls this skill allows
      - GET /listings
      - PATCH /listings/{id}
    ---
    The body: how the area works, and each endpoint's inputs. The model reads it when it loads the skill.

The model can call an endpoint only after loading a skill that lists it. Adding a capability = editing these files;
using Kohda for another business = another agent folder. core.md (next to this file) holds the rules every agent gets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from .config import settings

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

CORE = Path(__file__).with_name("core.md")


@dataclass(frozen=True)
class About:
    """One thing Kohda is told about the person with each chat (AGENT.md 'about'), without looking it up."""

    title: str
    path: str
    fields: tuple[str, ...]
    mine: str | None = None  # for lists: keep only the rows where this field is the person's email
    limit: int = 25


@dataclass(frozen=True)
class Agent:
    """AGENT.md: the business this assistant serves."""

    name: str
    app: str
    timezone: str
    api_prefix: str
    forward_headers: tuple[str, ...]
    staff_roles: frozenset[str]
    admin_roles: frozenset[str]
    blocked: tuple[tuple[str | None, re.Pattern[str]], ...]
    instant: tuple[tuple[str | None, re.Pattern[str]], ...]
    about: tuple[About, ...]
    location: dict[str, str]  # city, region, country: where web searches are focused
    persona: str = field(repr=False)

    @property
    def App(self) -> str:  # noqa: N802 - "the Hub" -> "The Hub" at the start of a sentence
        return self.app[:1].upper() + self.app[1:]

    def is_blocked(self, method: str, path: str) -> bool:
        return any((m is None or m == method) and p.search(path) for m, p in self.blocked)

    def is_instant(self, method: str, path: str) -> bool:
        """A change harmless enough to run without a Confirm card (AGENT.md 'instant'), e.g. making a share link."""
        return any((m is None or m == method) and p.search(path) for m, p in self.instant)


def _patterns(entries: list | None) -> tuple[tuple[str | None, re.Pattern[str]], ...]:
    """'^/auth' or 'DELETE ^/users/[^/]+$': a regular expression on the path, optionally after a method."""
    out = []
    for entry in entries or []:
        parts = str(entry).split(None, 1)
        method = parts[0] if len(parts) == 2 and parts[0] in METHODS else None
        out.append((method, re.compile(parts[1] if method else str(entry))))
    return tuple(out)


def _agent(path: Path) -> Agent:
    meta, body = _front_matter(path)
    for key in ("name", "app"):
        if not meta.get(key):
            raise ValueError(f"{path.name}: front matter needs '{key}'")
    api = meta.get("api") or {}
    roles = meta.get("roles") or {}
    timezone = str(meta.get("timezone") or "UTC")
    ZoneInfo(timezone)  # fail fast on a bad name
    return Agent(
        name=str(meta["name"]),
        app=str(meta["app"]),
        timezone=timezone,
        api_prefix="/" + str(api.get("prefix") or "").strip("/") if api.get("prefix") else "",
        forward_headers=tuple(str(h).lower() for h in api.get("forward_headers") or ("cookie", "authorization")),
        staff_roles=frozenset(map(str, roles.get("staff") or ())),
        admin_roles=frozenset(map(str, roles.get("admin") or ("admin",))),
        blocked=_patterns(meta.get("blocked")),
        instant=_patterns(meta.get("instant")),
        about=tuple(About(title=str(x["title"]), path=str(x["path"]), fields=tuple(map(str, x["fields"])),
                          mine=x.get("mine"), limit=int(x.get("limit", 25))) for x in meta.get("about") or ()),
        location={k: str(v) for k, v in (meta.get("location") or {}).items() if k in ("city", "region", "country")},
        persona=body,
    )


@dataclass(frozen=True)
class Endpoint:
    method: str
    template: str
    pattern: re.Pattern[str]

    def matches(self, method: str, path: str) -> bool:
        return method == self.method and bool(self.pattern.fullmatch(path))


@dataclass(frozen=True)
class Skill:
    name: str
    title: str
    description: str
    staff_only: bool
    endpoints: tuple[Endpoint, ...]
    body: str = field(repr=False)

    def allows(self, method: str, path: str) -> bool:
        return any(e.matches(method, path) for e in self.endpoints)


def _endpoint(spec: str, source: str) -> Endpoint:
    parts = spec.split()
    if len(parts) != 2 or parts[0] not in METHODS or not parts[1].startswith("/"):
        raise ValueError(f"{source}: bad endpoint {spec!r} (expected e.g. 'GET /listings/{{id}}')")
    method, template = parts
    regex = re.sub(r"\\\{[a-zA-Z_]+\\\}", r"[^/?#]+", re.escape(template))
    return Endpoint(method, template, re.compile(regex))


def _front_matter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not match:
        raise ValueError(f"{path.name}: missing the --- front matter ---")
    return yaml.safe_load(match.group(1)) or {}, match.group(2).strip()


def _parse(path: Path) -> Skill:
    meta, body = _front_matter(path)
    for key in ("name", "title", "description", "endpoints"):
        if not meta.get(key):
            raise ValueError(f"{path.name}: front matter needs '{key}'")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", meta["name"]):
        raise ValueError(f"{path.name}: name must be lowercase letters, digits and dashes")
    return Skill(
        name=meta["name"],
        title=str(meta["title"]),
        description=" ".join(str(meta["description"]).split()),
        staff_only=bool(meta.get("staff_only", False)),
        endpoints=tuple(_endpoint(str(e), path.name) for e in meta["endpoints"]),
        body=body,
    )


@lru_cache
def load_all(folder: Path | None = None) -> tuple[Agent, dict[str, Skill]]:
    """(AGENT.md, skills by name). Read once; restart Kohda after editing the files."""
    folder = folder or settings().agent_path
    agent = _agent(folder / "AGENT.md")
    skills: dict[str, Skill] = {}
    for path in sorted((folder / "skills").glob("*.md")):
        skill = _parse(path)
        if skill.name in skills:
            raise ValueError(f"Two skills are named {skill.name!r}")
        skills[skill.name] = skill
    return agent, skills


def agent() -> Agent:
    return load_all()[0]


def visible(is_staff: bool) -> list[Skill]:
    return [s for s in load_all()[1].values() if is_staff or not s.staff_only]


def skill(name: str, is_staff: bool) -> Skill | None:
    found = load_all()[1].get(name)
    return found if found and (is_staff or not found.staff_only) else None


def split_path(path: str) -> str:
    """The path without its query string or fragment."""
    return re.split(r"[?#]", path, maxsplit=1)[0]


def check(method: str, path: str, loaded: list[str], is_staff: bool) -> tuple[Skill | None, str | None]:
    """Which loaded skill allows this call, or why it isn't allowed (said to the model)."""
    method = method.upper()
    bare = split_path(path)
    if method not in METHODS:
        return None, f"Unknown method {method}."
    if not bare.startswith("/") or ".." in bare or "//" in bare:
        return None, "The path must start with / and be an API path from a loaded skill."
    if agent().is_blocked(method, bare):
        return None, f"That part of {agent().app} is not available here."
    for name in loaded:
        s = skill(name, is_staff)
        if s and s.allows(method, bare):
            return s, None
    owners = [s.name for s in visible(is_staff) if s.allows(method, bare)]
    if owners:
        return None, f"Load the skill first: {', '.join(owners)}."
    return None, f"{method} {bare} is not in any skill you can use. Tell the person this can't be done here and where in {agent().app} to do it."


def system_prompt(is_staff: bool, search: bool = False, fetch: bool = False) -> str:
    """AGENT.md, the core rules, and the catalog of skills this person can use. Stable per role and web settings (prompt
    cache). Lines of core.md starting with a {tag} are kept only when it applies: {web} (search or fetch on), {no web},
    {search}, {fetch}, {fetch only} (pages can be read but not searched for)."""
    a = agent()
    on = {"web": search or fetch, "no web": not (search or fetch), "search": search, "fetch": fetch, "fetch only": fetch and not search}
    kept = []
    for line in CORE.read_text(encoding="utf-8").splitlines():
        tag = re.match(r"^\{([a-z ]+)\} ?", line)
        if tag and tag.group(1) in on:
            if not on[tag.group(1)]:
                continue
            line = line[tag.end():]
        kept.append(line)
    core = "\n".join(kept).strip().replace("{App}", a.App).replace("{app}", a.app)
    lines = [f"- {s.name}: {s.description}" for s in visible(is_staff)]
    return f"{a.persona}\n\n{core}\n\n# Skills you can load\n\n" + "\n".join(lines)
