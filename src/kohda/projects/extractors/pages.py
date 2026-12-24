"""Pages: React Router (objects and <Route> elements), Vue Router, Next.js (app/ and pages/), SvelteKit, Nuxt."""

from __future__ import annotations

import re

from kohda.projects.extractors.base import Extractor, line_of
from kohda.projects.models import Page

ROUTER_OBJECT = re.compile(r"\bpath\s*:\s*(['\"`])([^'\"`]*)\1")
ROUTE_ELEMENT = re.compile(r"<Route\b[^>]*?\bpath\s*=\s*(?:\{\s*)?(['\"`])([^'\"`]*)\1[^>]*?(?:element\s*=\s*\{\s*<(\w+))?")
FRONTEND = re.compile(r"\.(t|j)sx?$|\.vue$")


def _router(path: str, text: str) -> list[Page]:
    react = re.search(r"\b(react-router|createBrowserRouter|<Routes\b|<Route\b)", text)
    vue = re.search(r"\b(vue-router|createRouter)\b", text)
    if not (react or vue):
        return []
    out = []
    for m in ROUTE_ELEMENT.finditer(text):
        out.append(Page(route=m.group(2) or "/", summary=f"shows <{m.group(3)}>" if m.group(3) else "", file=path,
                        line=line_of(text, m.start())))
    for m in ROUTER_OBJECT.finditer(text):
        route = m.group(2)
        if route.startswith(("http", "./", "../")) or route.endswith((".ts", ".js", ".json")):
            continue
        out.append(Page(route=route or "/", file=path, line=line_of(text, m.start())))
    return out


def _file_route(folder: str) -> str:
    parts = []
    for part in folder.split("/"):
        if not part or (part.startswith("(") and part.endswith(")")) or part.startswith(("@", "_")):
            continue
        part = re.sub(r"^\[\[?\.\.\.(\w+)\]\]?$", r":\1*", part)
        part = re.sub(r"^\[(\w+)\]$", r":\1", part)
        parts.append(part)
    return "/" + "/".join(parts)


FILE_ROUTES = [
    (re.compile(r"(?:^|/)app/(.*?)/?page\.(?:t|j)sx?$"), "Next.js"),
    (re.compile(r"(?:^|/)src/routes/(.*?)/?\+page\.svelte$"), "SvelteKit"),
    (re.compile(r"(?:^|/)pages/(?!api/)(.*?)(?:/?index)?\.(?:t|j)sx?$"), "Next.js"),
    (re.compile(r"(?:^|/)pages/(.*?)(?:/?index)?\.vue$"), "Nuxt"),
]


def _file_routes_wants(path: str) -> bool:
    return any(rx.search(path) for rx, _ in FILE_ROUTES)


def _file_routes(path: str, text: str) -> list[Page]:
    for rx, framework in FILE_ROUTES:
        m = rx.search(path)
        if m:
            name = m.group(1)
            if name.rsplit("/", 1)[-1] in ("_app", "_document", "_error", "404", "500"):
                return []
            return [Page(route=_file_route(name), summary=f"{framework} page", file=path, line=1)]
    return []


EXTRACTORS = [
    Extractor("router", lambda p: bool(FRONTEND.search(p)) and not _file_routes_wants(p), _router),
    Extractor("file-routes", _file_routes_wants, _file_routes),
]
