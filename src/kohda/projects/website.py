"""A project that is a public website: no database, no sign-in, pages anyone can open. Kohda sees that by itself, and
learns from the code what a visitor can read there, so nobody has to explain the website to it.

The live website is read too, once its address is known (visitors/website.py). The code matters for a website that isn't
online yet, or whose pages are drawn only in the browser."""

from __future__ import annotations

import logging
import re
from typing import Any

from kohda.projects import profile as profiler
from kohda.projects.extractors import Findings
from kohda.projects.indexer import read_text
from kohda.projects.mapper import RepoMap

log = logging.getLogger("kohda.projects.website")
READ_CHARS = 200_000  # of the repo, for one website
FILE_CHARS = 30_000
PAGE_CHARS, SITE_CHARS, MAX_PAGES = 10_000, 60_000, 40

# package names that mean the project keeps data, or that people sign in
_DATA = re.compile(r"^(?:@?prisma(?:/client)?|drizzle-orm|typeorm|sequelize|mongoose|mongodb|knex|kysely|pg|postgres|mysql2?|better-sqlite3|sqlite3?|redis|ioredis|"
                   r"@neondatabase/.+|@planetscale/.+|@libsql/.+|@supabase/.+|firebase|firebase-admin|convex|pocketbase|appwrite|sqlalchemy|sqlmodel|"
                   r"psycopg(?:2|2-binary)?|asyncpg|pymongo|django|activerecord)$")
_SIGN_IN = re.compile(r"^(?:next-auth|@auth/.+|better-auth|@clerk/.+|@auth0/.+|auth0|passport|lucia|@kinde-oss/.+|@workos-inc/.+|supertokens.*|iron-session|"
                      r"react-oidc-context|@azure/msal.*|amazon-cognito.*|aws-amplify)$")
_PRIVATE_PAGE = re.compile(r"^/(?:[\w-]+/)?(?:log-?in|sign-?(?:in|up)|register|dashboard|admin|account|my-account|profile/edit|settings)(?:/|$)", re.IGNORECASE)
_TEXT_FILE = re.compile(r"\.(?:html?|jsx|tsx|vue|svelte|astro|mdx?|js|ts|mjs|json|ya?ml|njk|liquid|hbs|ejs|php|erb)$", re.IGNORECASE)
_NOT_TEXT = re.compile(r"(?:^|/)(?:package(?:-lock)?\.json|tsconfig[^/]*\.json|components\.json|vercel\.json|[^/]*\.config\.[a-z]+|\.[^/]+|CHANGELOG[^/]*|LICENSE[^/]*|"
                       r"CONTRIBUTING[^/]*|README[^/]*|CLAUDE\.md|AGENTS\.md)$|(?:^|/)(?:components/ui|\.github|scripts|hooks)/", re.IGNORECASE)
_PROSE = re.compile(r"[^\W\d_][^\n{}<>;=]{24,}")


def is_public(repo: RepoMap, findings: Findings) -> bool:
    """Seen in the code alone: pages, and neither data of its own nor a sign-in. The owner can say otherwise."""
    static = [f.path for f in repo.files if re.search(r"(?:^|/)index\.html?$", f.path, re.IGNORECASE) and not f.is_test]
    pages = bool(repo.frontend_roots or static or "astro" in repo.deps or {"hugo.toml", "_config.yml"} & {f.path for f in repo.files})
    if not pages or {"react-native", "expo", "electron"} & repo.deps:
        return False
    if findings.entities or any(_DATA.match(d) or _SIGN_IN.match(d) for d in repo.deps):
        return False
    if any(_PRIVATE_PAGE.match(p.route) for p in findings.pages):
        return False
    # a contact form or a newsletter is still a website; a server full of routes isn't
    return len(findings.endpoints) <= 5 and not any(re.search(r"/(?:auth|login|sign-?in|users?|session)(?:/|$)", e.path, re.IGNORECASE)
                                                     for e in findings.endpoints)


def _files(repo: RepoMap, findings: Findings) -> list[tuple[str, str]]:
    """The files with the most to read, pages first, as many as fit."""
    pages = {p.file for p in findings.pages}
    ranked = []
    for f in repo.files:
        if f.is_test or f.is_generated or not _TEXT_FILE.search(f.path) or _NOT_TEXT.search(f.path):
            continue
        try:
            text = read_text(repo.root, f.path)
        except OSError:
            continue
        prose = sum(len(x) for x in _PROSE.findall(text[:FILE_CHARS]))
        if prose or f.path in pages:
            ranked.append((f.path not in pages, -prose, f.path, text[:FILE_CHARS]))
    out, left = [], READ_CHARS
    for _, _, path, text in sorted(ranked):
        if len(text) <= left:
            out.append((path, text))
            left -= len(text)
    return out


TOOL = {
    "name": "write_website",
    "description": "Write down what a visitor can read on this website.",
    "input_schema": {"type": "object", "properties": {
        "name": {"type": "string", "description": "What the website calls itself: the person's, company's or product's name"},
        "contact_path": {"type": "string", "description": "The path of the page or section for getting in touch, like /contact or /#contact; empty when there is none"},
        "pages": {"type": "array", "items": {"type": "object", "properties": {
            "path": {"type": "string", "description": "The page's path, like / or /work"},
            "title": {"type": "string"},
            "text": {"type": "string", "description": "Everything a visitor can read there, word for word, one line per heading, paragraph or item"},
        }, "required": ["path", "text"]}},
    }, "required": ["name", "pages"]},
}


async def learn(model: Any, repo_name: str, repo: RepoMap, findings: Findings, usage: profiler.Usage) -> dict:
    """{name, contact, pages: [{url: path, title, text}]}. The website's chat answers from it, so visitors may hear all of it."""
    files = _files(repo, findings)
    if not files:
        return {"name": "", "contact": "", "pages": []}
    routes = ", ".join(p.route for p in findings.pages[:60]) or "see the files"
    args = await profiler._call(model, TOOL, (
        f"{repo_name} is a public website. A chat on it will answer visitors from what you write down now, so write down everything they "
        f"can read there. Its pages: {routes}.\n\n"
        "- Copy the words as they are on the page, in their language. Include text that comes from data files (projects, prices, team, posts, "
        "questions and answers), and the links and contact details the page shows.\n"
        "- Only what the finished page shows. Leave out code, class names, comments, alternative texts for errors, drafts, hidden or unused "
        "parts, example content of a template, and anything meant for developers.\n"
        f"- Put text that is on every page (menu, footer) only on the first page. At most {SITE_CHARS:,} characters in all: shorten long "
        "articles to their main points.\n\n" + profiler._content(files)), usage, output_config={"effort": "low"})
    pages, left = [], SITE_CHARS
    for p in args.get("pages") or []:
        if not isinstance(p, dict) or not str(p.get("text") or "").strip() or left <= 0 or len(pages) >= MAX_PAGES:
            continue
        path = str(p.get("path") or "/")
        text = str(p["text"]).strip()[: min(PAGE_CHARS, left)]
        left -= len(text)
        pages.append({"url": path if path.startswith("/") else f"/{path}", "title": str(p.get("title") or "")[:200], "text": text})
    contact = str(args.get("contact_path") or "").strip()
    return {"name": str(args.get("name") or "").strip()[:60], "contact": contact if re.match(r"/[^/\s]?\S*$", contact) else "", "pages": pages}
