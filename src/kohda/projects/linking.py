"""Projects made of more than one repository: a frontend and its backend.

Most people onboard the repo they know (often the frontend) and don't know where the rest lives. Kohda looks for it:
the frontend's code says where its API is (an API address setting, a proxy or rewrite), and the person's GitHub repos
are matched against that and against the project's name (shop-web ↔ shop-api). The person answers one question:
"Is this your app's backend?"."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from kohda.projects.models import Project
from kohda.projects.repository import ProjectRepo

MAX_LINKED = 3  # other repos per project
# Where a frontend says where its API is.
_CONFIG = re.compile(r"(^|/)(\.env(\.[\w-]+)?|vercel\.json|netlify\.toml|_redirects|(next|vite|nuxt|svelte|astro|webpack)\.config\.\w+|"
                     r"package\.json|app\.json|config\.\w+)$|(^|/)(api|apis|services?|lib|utils?|config|http|axios|client)[\w./-]*\.(ts|tsx|js|jsx|mjs|vue|svelte|dart|swift|kt)$",
                     re.IGNORECASE)
_URL = re.compile(r"https?://([a-z0-9][a-z0-9.-]*\.[a-z]{2,}|localhost)(:\d+)?(/[\w./-]*)?", re.IGNORECASE)
_API_WORDS = re.compile(r"api|backend|server|base_?url|endpoint|proxy|rewrites?|destination", re.IGNORECASE)
_NOT_AN_API = ("github.com", "githubusercontent.com", "googleapis.com", "gstatic.com", "google.com", "fonts.", "cdn",
               "npmjs", "unpkg", "jsdelivr", "schema.org", "w3.org", "example.com", "localhost", "vercel.com", "sentry.io",
               "stripe.com", "clerk.", "auth0.com", "supabase.co", "firebaseio.com", "firebaseapp.com", "cloudinary",
               "youtube", "twitter", "facebook", "instagram", "linkedin", "mozilla", "reactjs", "nextjs.org", "tailwind")
_SUFFIX = re.compile(r"([-_.](frontend|front|fe|web|webapp|client|ui|app|site|www|backend|back|be|api|server|service|svc|"
                     r"core|admin|dashboard|mobile))+$", re.IGNORECASE)
_BACKEND = re.compile(r"(backend|back|be|api|server|service|svc|core)$", re.IGNORECASE)


@dataclass
class Suggestion:
    repo: str
    branch: str
    private: bool
    why: str
    score: int

    def as_json(self) -> dict:
        return {"repo": self.repo, "branch": self.branch, "private": self.private, "why": self.why}


def stem(name: str) -> str:
    """shop-web, shop_frontend, shop-api → shop."""
    return _SUFFIX.sub("", name.lower()) or name.lower()


async def api_hosts(repo: ProjectRepo, project: Project, files: int = 60) -> list[str]:
    """Hosts the project's code calls as its API, most mentioned first (read from the onboarded files)."""
    seen: dict[str, int] = {}
    paths = [p for p, _ in await repo.paths(project.id) if _CONFIG.search(p) and "node_modules" not in p][:files]
    for path in paths:
        row = await repo.file(project.id, path)
        if not row:
            continue
        for line in row.content.splitlines()[:4000]:
            if not _API_WORDS.search(line):
                continue
            for m in _URL.finditer(line):
                host = m.group(1).lower()
                if any(x in host for x in _NOT_AN_API):
                    continue
                seen[host] = seen.get(host, 0) + 1
    return sorted(seen, key=lambda h: -seen[h])[:10]


def _host_words(host: str) -> set[str]:
    return {w for w in re.split(r"[.-]", host) if len(w) > 2 and w not in ("www", "com", "net", "org", "app", "api", "dev",
                                                                         "onrender", "vercel", "herokuapp", "railway",
                                                                         "fly", "netlify", "azurewebsites", "run")}


def rank(project: Project, repos: list, hosts: list[str], homepages: dict[str, str]) -> list[Suggestion]:
    """The person's repos most likely to be the rest of this project, best first. `repos` are RepoInfo."""
    taken = {r.lower() for r, _ in project.repos}
    mine = stem(project.repo_full_name.split("/", 1)[1])
    owner = project.repo_full_name.split("/", 1)[0].lower()
    out: list[Suggestion] = []
    for info in repos:
        if info.full_name.lower() in taken:
            continue
        name = info.full_name.split("/", 1)[1]
        score, why = 0, []
        page = urlsplit(homepages.get(info.full_name) or "").hostname or ""
        if page and page.lower() in hosts:
            score += 10
            why.append(f"the app calls {page}, this repo's website")
        words = {w for h in hosts for w in _host_words(h)}
        if stem(name) == mine and stem(name):
            score += 5
            why.append(f"its name matches {project.repo_full_name.split('/', 1)[1]}")
        elif words and (stem(name) in words or any(w in name.lower() for w in words)):
            score += 4
            why.append(f"its name matches the API address ({hosts[0]})")
        if score and _BACKEND.search(name.lower()):
            score += 2
        if score and info.full_name.split("/", 1)[0].lower() == owner:
            score += 1
        if score >= 4:
            out.append(Suggestion(repo=info.full_name, branch=info.default_branch, private=info.private,
                                  why="Kohda thinks so because " + " and ".join(why) + ".", score=score))
    return sorted(out, key=lambda s: -s.score)[:3]
