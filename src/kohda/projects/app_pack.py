"""An app that describes itself: the "app pack" its server sends, instead of a repository Kohda would clone.

The pack is an agent folder as text (docs/agent-folder.md): AGENT.md, the skill files and, if the app has one, THEME.md.
It becomes the project's profile, so the review, the approval and the chat panel work as for an onboarded repo.

The app owns these files. When it sends a new pack, the new profile is used at once if Kohda can do no more with it than
before. If it adds actions or loosens a rule, the approved profile stays in use until an owner or admin has looked."""

from __future__ import annotations

import hashlib
import re
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, Field, StringConstraints

from kohda.agent_folder.skills import (
    Agent,
    Folder,
    Skill,
    agent_from,
    endpoint_from,
    skill_from,
)
from kohda.core.secrets import SECRET_LINE
from kohda.projects.models import (
    Colours,
    Domain,
    Edits,
    Endpoint,
    Feature,
    Profile,
    Project,
    SkillFile,
    StoredProfile,
)
from kohda.projects.repository import ProjectRepo

MAX_ACTIONS = 1500
MAX_RULES = 200


class PackError(ValueError):
    """A sentence for the app's admin: which file is wrong, and how."""


class Pack(BaseModel):
    agent: Annotated[str, StringConstraints(min_length=10, max_length=100_000)]
    skills: dict[Annotated[str, StringConstraints(max_length=100)], Annotated[str, StringConstraints(max_length=60_000)]] = Field(max_length=100)
    theme: Annotated[str, StringConstraints(max_length=20_000)] | None = None

    def hash(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def _rules(text: str, key: str) -> list[str]:
    """AGENT.md's blocked or instant list, as written."""
    meta = yaml.safe_load(text.split("\n---\n", 1)[0].removeprefix("---\n")) or {}
    found = meta.get(key) or []
    if not isinstance(found, list):
        raise PackError(f"AGENT.md: '{key}' must be a list.")
    return [str(x) for x in found]


def _safe_rule(rule: str) -> None:
    """These patterns run on Kohda's server, for every action: none that could take forever on an odd path."""
    if len(rule) > 300 or re.search(r"\)[*+{]", rule) or len(re.findall(r"(?<!\\)[*+]", rule)) > 4:
        raise PackError(f"AGENT.md: the pattern {rule[:80]!r} is too complicated. Use several simple ones.")


def read(pack: Pack) -> tuple[Agent, dict[str, Skill]]:
    """The pack's files, checked as strictly as an agent folder on disk. Raises PackError."""
    for name, text in {"AGENT.md": pack.agent, **pack.skills}.items():
        if SECRET_LINE.search(text):
            raise PackError(f"{name} has a line that looks like a password or key. Take it out and send it again.")
    try:
        rules = [*_rules(pack.agent, "blocked"), *_rules(pack.agent, "instant")]
        if len(rules) > MAX_RULES:
            raise PackError(f"AGENT.md has too many blocked and instant patterns (at most {MAX_RULES}).")
        for rule in rules:
            _safe_rule(rule)
        agent = agent_from(pack.agent)
        skills: dict[str, Skill] = {}
        for file, text in sorted(pack.skills.items()):
            skill = skill_from(text, file)
            if skill.name in skills:
                raise PackError(f"Two skills are named {skill.name!r}.")
            skills[skill.name] = skill
    except PackError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, re.error, yaml.YAMLError) as e:
        raise PackError(f"The app's files couldn't be read: {str(e)[:300]}") from e
    if not agent.app_api or not agent.api_prefix:
        raise PackError("AGENT.md needs 'api: prefix:' (where the app's API is, like /api/v1).")
    if agent.uploads and not re.fullmatch(r"(/[\w-]+)+", agent.uploads):
        raise PackError("AGENT.md: 'api: uploads:' must be a path like /assistant/uploads.")
    if agent.server and not re.fullmatch(r"(/[\w-]+)+", agent.server):
        raise PackError("AGENT.md: 'api: server:' must be a path like /kohda-connect/server.")
    if not skills:
        raise PackError("The app sent no skill files.")
    if sum(len(s.endpoints) for s in skills.values()) > MAX_ACTIONS:
        raise PackError(f"The skills list too many actions (at most {MAX_ACTIONS}).")
    return agent, skills


def _colours(theme: str | None) -> Colours:
    if not theme:
        return Colours(note="The app sent no THEME.md.")
    from kohda.theme.loader import theme_from
    from kohda.theme.scan import ThemeError, read_theme_text

    try:
        t = theme_from(read_theme_text(theme, "THEME.md"), "THEME.md")
    except (ThemeError, ValueError) as e:
        raise PackError(str(e)[:300]) from e
    return Colours(found=True, light=t["light"], dark=t["dark"] or {}, font=t["font"] or "", note="From the app's THEME.md.")


def _actions(agent: Agent, skills: dict[str, Skill]) -> list[Endpoint]:
    """Every action the skills list, once. Its roles are the staff's when only staff skills have it."""
    staff = sorted(agent.staff_roles | agent.admin_roles)
    out: dict[str, Endpoint] = {}
    open_to_all: set[str] = set()
    for s in skills.values():
        for e in s.endpoints:
            key = f"{e.method} {e.template}"
            out.setdefault(key, Endpoint(method=e.method, path=e.template, summary=s.title, change=e.method != "GET",
                                         blocked=agent.is_blocked(e.method, e.template)))
            if not s.staff_only:
                open_to_all.add(key)
    for key, ep in out.items():
        ep.roles = [] if key in open_to_all else staff
    return list(out.values())


def profile_of(pack: Pack, name: str) -> Profile:
    """The project's profile, from the app's own words: no AI reads or rewrites them. `agent_md` keeps the whole AGENT.md
    (front matter too), so the chat can read its rules again."""
    agent, skills = read(pack)
    first = next((p for p in agent.persona.split("\n\n") if p.strip() and not p.startswith("#")), "")
    return Profile(
        name=name, summary=" ".join(first.split())[:2000], domain=Domain(),
        features=[Feature(title=s.title, summary=s.description) for s in skills.values()],
        endpoints=_actions(agent, skills), agent_md=pack.agent,
        skills=[SkillFile(name=s.name, title=s.title, description=s.description, body=s.body, staff_only=s.staff_only, private=s.private,
                          endpoints=[f"{e.method} {e.template}" for e in s.endpoints]) for s in skills.values()],
        blocked_paths=_rules(pack.agent, "blocked"), prompt_ideas=list(agent.prompt_ideas), colours=_colours(pack.theme),
        notes=["The app describes itself: these files come from its own server."])


def widened(old: Profile, new: Profile) -> list[str]:
    """What Kohda could do with the new files that it couldn't before, in plain words ([] = nothing)."""
    out = []
    before = {e.key: e for e in old.endpoints if not e.blocked}
    now = {e.key: e for e in new.endpoints if not e.blocked}
    if added := sorted(now.keys() - before.keys()):
        out.append(f"{len(added)} new action{'s' if len(added) > 1 else ''}: " + ", ".join(added[:10]) + ("…" if len(added) > 10 else ""))
    opened = sorted(k for k in now.keys() & before.keys() if before[k].roles and (not now[k].roles or set(now[k].roles) - set(before[k].roles)))
    if opened:
        out.append("Open to more people: " + ", ".join(opened[:10]) + ("…" if len(opened) > 10 else ""))
    if gone := sorted(set(old.blocked_paths) - set(new.blocked_paths)):
        out.append("No longer blocked: " + ", ".join(gone[:10]))
    if instant := sorted(set(_rules(new.agent_md, "instant")) - set(_rules(old.agent_md, "instant"))):
        out.append("Runs without Confirm: " + ", ".join(instant[:10]))
    a, b = agent_from(old.agent_md), agent_from(new.agent_md)
    if (b.staff_roles | b.admin_roles) - (a.staff_roles | a.admin_roles) or b.admin_roles - a.admin_roles:
        out.append("More roles count as staff or admin.")
    if a.api_prefix != b.api_prefix:
        out.append(f"The app's API moved from {a.api_prefix} to {b.api_prefix}.")
    if b.open_channels and not a.open_channels:
        out.append("In shared Slack channels, Kohda may use private skills and the person's own apps and notes. Others there can read the answers.")
    was = {s.name: s for s in old.skills}
    shown = [s.name for s in new.skills if s.name in was and ((was[s.name].private and not s.private) or (was[s.name].staff_only and not s.staff_only))]
    if shown:
        out.append("Skills open to more people: " + ", ".join(sorted(shown)))
    return out


async def receive(repo: ProjectRepo, project: Project, pack: Pack) -> dict[str, Any]:
    """Keep a pack the app sent. {"status": "unchanged" | "ready" | "review", "changes": [why it needs a look]}"""
    digest = pack.hash()
    if digest == project.pack_hash and project.latest_profile_id:
        return {"status": "ready" if project.latest_profile_id == project.approved_profile_id else "review", "changes": [], "unchanged": True}
    profile = profile_of(pack, project.name)
    approved = await repo.profile(project.id, project.approved_profile_id) if project.approved_profile_id else None
    last = approved or (await repo.profile(project.id, project.latest_profile_id) if project.latest_profile_id else None)
    keys = {e.key for e in profile.endpoints}
    # The owner's switches stay; the words are the app's own, so no other edit is carried over.
    edits = Edits(endpoint_switches={k: v for k, v in last.edits.endpoint_switches.items() if k in keys},
                  allow_deletes=last.edits.allow_deletes) if last else Edits()
    changes = widened(approved.profile, profile) if approved else []
    sp = await repo.add_profile(project.id, None, None, profile, edits)
    if profile.colours.found:
        await repo.set_colours(project.id, profile.colours.model_dump(mode="json"))
    if approved and not changes:
        await repo.approve(project.id, sp.id, approved.approved_by)
    await repo.set_pack(project.id, digest)  # last: a pack that failed half way is taken again
    return {"status": "ready" if approved and not changes else "review", "changes": changes, "unchanged": False}


_folders: dict[tuple[str, str], Folder] = {}  # by profile and address; a profile's files never change (a new pack = a new one)


def folder_of(project: Project, sp: StoredProfile) -> Folder:
    """The approved files as an agent folder: what the in-app chat works from."""
    key = (sp.id, project.app_url)
    if key not in _folders:
        while len(_folders) >= 50:
            _folders.pop(next(iter(_folders)))
        skills = {s.name: Skill(name=s.name, title=s.title, description=s.description, staff_only=s.staff_only, private=s.private, body=s.body,
                                endpoints=tuple(endpoint_from(e, s.name) for e in s.endpoints)) for s in sp.profile.skills}
        _folders[key] = Folder(agent_from(sp.profile.agent_md), skills, project.app_url)
    return _folders[key]


async def folder(repo: ProjectRepo, project: Project) -> Folder | None:
    """An app's approved folder. None: nothing is approved yet, or it's a repository's project."""
    if project.kind != "app" or not project.approved_profile_id:
        return None
    if found := _folders.get((project.approved_profile_id, project.app_url)):
        return found
    sp = await repo.profile(project.id, project.approved_profile_id)
    return folder_of(project, sp) if sp else None
