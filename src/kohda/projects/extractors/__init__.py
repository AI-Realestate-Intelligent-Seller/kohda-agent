"""Finding what an app has, with plain code: its endpoints, its data (entities) and its pages.

Each framework is one small function (file path + text → findings) in endpoints.py, entities.py or pages.py, listed in
that module's EXTRACTORS. run_all() gives every text file to the extractors that want it. What they find is marked
source="found" with its file and line; Claude fills in only what they miss (marked "inferred")."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from kohda.projects.extractors import endpoints, entities, pages
from kohda.projects.mapper import RepoMap
from kohda.projects.models import Endpoint, Entity, Page

log = logging.getLogger("kohda.projects.extractors")
MAX_BYTES = 400_000  # bigger files aren't scanned (generated bundles, data)


@dataclass
class Findings:
    endpoints: list[Endpoint] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    files: set[str] = field(default_factory=set)  # files that had any finding (read first by Claude)

    def counts(self) -> str:
        return f"{len(self.endpoints)} endpoints, {len(self.entities)} data models, {len(self.pages)} pages"


def _dedupe(items: list, key) -> list:
    seen, out = set(), []
    for item in items:
        k = key(item)
        if k not in seen:
            seen.add(k)
            out.append(item)
    return out


# Role guards on a route's line (or the few lines above it: decorators): requireRole("admin"), @Roles('admin', 'broker'),
# requireAdmin, admin_required, IsAdminUser, is_staff, authorize('admin')…
_ROLE_CALL = re.compile(r"""(?:require_?roles?|has_?roles?|roles?_required|authorize|allow_?roles?|@Roles|check_?role|only_?roles?)\s*\(\s*\[?\s*((?:['"][\w-]+['"]\s*,?\s*)+)""", re.IGNORECASE)
_ADMIN = re.compile(r"require_?admin|admin_?required|is_?admin\b|IsAdminUser|is_staff|staff_member_required|admin_?only|ensureAdmin", re.IGNORECASE)


def _guards(text: str) -> list[str]:
    roles = {r.lower() for m in _ROLE_CALL.finditer(text) for r in re.findall(r"['\"]([\w-]+)['\"]", m.group(1))}
    if _ADMIN.search(text):
        roles.add("admin")
    return sorted(roles)


def _learn_roles(repo: RepoMap, found: list[Endpoint]) -> None:
    lines: dict[str, list[str]] = {}
    for e in found:
        if not e.file or not e.line or e.roles:
            continue
        if e.file not in lines:
            try:
                lines[e.file] = (repo.root / e.file).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines[e.file] = []
        near = "\n".join(lines[e.file][max(0, e.line - 4): e.line + 1])
        e.roles = _guards(near)


def run_all(repo: RepoMap) -> Findings:
    found = Findings()
    for f in repo.files:
        if f.is_test or f.is_generated or f.size > MAX_BYTES or f.kind == "doc":
            continue
        try:
            text = (repo.root / f.path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for group, target in ((endpoints.EXTRACTORS, found.endpoints), (entities.EXTRACTORS, found.entities),
                              (pages.EXTRACTORS, found.pages)):
            for extractor in group:
                if not extractor.wants(f.path):
                    continue
                try:
                    items = extractor.run(f.path, text)
                except Exception:  # one odd file never stops onboarding
                    log.warning("extractor %s failed on %s", extractor.name, f.path, exc_info=True)
                    continue
                if items:
                    target.extend(items)
                    found.files.add(f.path)
    found.endpoints = _dedupe(found.endpoints, lambda e: e.key)
    _learn_roles(repo, found.endpoints)
    found.entities = _dedupe(found.entities, lambda e: e.name.lower())
    found.pages = _dedupe(found.pages, lambda p: p.route)
    return found
