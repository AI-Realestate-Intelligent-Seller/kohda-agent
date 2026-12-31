"""Reading a public website: the text a visitor could read there, and nothing else. Never the repository.

Every address is looked up, checked to be on the internet, and connected to as it was checked (as database/bridge does).
Redirects are followed only within the site."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from kohda.database.connect import DbError, _addresses, _local

MAX_PAGES = 40
MAX_BYTES = 3_000_000
PAGE_CHARS = 10_000
SITE_CHARS = 80_000  # all pages together: they go with every question
AT_ONCE = 6
SECONDS = 50  # one reading of the site
_FILE = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|ico|pdf|zip|mp4|webm|mp3|css|js|json|xml|txt|woff2?)$", re.IGNORECASE)
_SKIP = re.compile(r"^/(?:api|admin|_next|cdn-cgi|wp-admin|cart|checkout|account|login|sign-?in)(?:/|$)", re.IGNORECASE)


class WebsiteError(Exception):
    """A sentence for the owner."""


class NoText(WebsiteError):
    """It is online, but its pages are drawn only in the browser."""


async def request(method: str, url: str, *, body: Any = None, seconds: float = 12) -> tuple[int, httpx.Headers, bytes]:
    u = urlsplit(url)
    host = u.hostname or ""
    if not host or u.username or (u.scheme != "https" and not (_local() and u.scheme == "http")):
        raise WebsiteError("The address must start with https://")
    try:
        ip = (await _addresses(host, u.port or (443 if u.scheme == "https" else 80)))[0]
    except DbError:
        raise WebsiteError(f"{host} can't be found on the internet.") from None
    headers = {"Host": u.netloc, "User-Agent": "Kohda-Visitor", "Accept": "application/json" if body is not None else "text/html,application/xml"}
    try:
        async with asyncio.timeout(seconds), httpx.AsyncClient(timeout=seconds, follow_redirects=False, trust_env=False) as client, client.stream(
                method, httpx.URL(url).copy_with(host=ip), headers=headers, extensions={"sni_hostname": host},
                **({"json": body} if body is not None else {})) as res:
            raw = b""
            async for part in res.aiter_bytes():
                raw += part
                if len(raw) > MAX_BYTES:
                    break
            return res.status_code, res.headers, raw
    except (httpx.HTTPError, TimeoutError) as e:
        raise WebsiteError(f"{host} didn't answer.") from e


class _Text(HTMLParser):
    SILENT = {"script", "style", "noscript", "svg", "template", "iframe", "select"}
    BLOCKS = {"p", "div", "section", "article", "header", "footer", "main", "li", "ul", "ol", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6",
              "dt", "dd", "button", "figcaption", "nav", "form", "label", "details", "summary", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self.title = ""
        self.site_name = ""
        self.silent = 0
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag in self.SILENT:
            self.silent += 1
        elif tag == "title" and not self.silent:
            self.in_title = True
        elif tag == "a" and a.get("href"):
            href = a["href"] or ""
            self.links.append(href)
            if href.startswith(("mailto:", "tel:")):
                self.parts.append(f" {href.partition(':')[2].partition('?')[0]} ")
        elif tag == "meta" and (a.get("name") or "").lower() == "description" and a.get("content"):
            self.parts.append(f"{a['content']}\n")
        elif tag == "meta" and a.get("property") == "og:site_name":
            self.site_name = (a.get("content") or "").strip()
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SILENT:
            self.silent = max(0, self.silent - 1)
        if tag == "title":
            self.in_title = False
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.silent:
            return
        if self.in_title:
            self.title += data
        else:
            self.parts.append(data)


def text_of(html: str) -> tuple[str, list[str], list[str]]:
    """(title, lines, links) of a page."""
    p = _Text()
    p.feed(html)
    p.close()
    lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(p.parts).split("\n")]
    out: list[str] = []
    for line in lines:
        if line and line not in out[-3:]:
            out.append(line)
    return re.sub(r"\s+", " ", p.title).strip()[:200], out, p.links


def name_of(html: str) -> str:
    """What the website calls itself, for its visitors: its own name, or the shortest part of its home page's title."""
    p = _Text()
    p.feed(html)
    parts = [x.strip() for x in re.split(r"\s+[|–—·•-]\s+|\s*[|·•]\s*|:\s+", re.sub(r"\s+", " ", p.title))]
    names = [x for x in parts if x and x.lower() not in ("home", "homepage", "home page", "welcome")]
    return (p.site_name or min(names, key=len, default=""))[:60]


def _path(origin: str, base: str, href: str, any_host: bool = False) -> str | None:
    """The path of a page of this site, or None. `any_host`: a sitemap names the site's real domain even on a preview."""
    try:
        u = urlsplit(urljoin(base, href.strip()))
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or (not any_host and f"{u.scheme}://{u.netloc}".lower() != origin):
        return None
    path = u.path or "/"
    path = path.rstrip("/") or "/"
    return None if _FILE.search(path) or _SKIP.match(path) or len(path) > 300 else path


async def _page(origin: str, path: str) -> tuple[str, str]:
    """(final path, html); "" when it isn't a page."""
    for _ in range(4):
        status, headers, raw = await request("GET", origin + path)
        if status in (301, 302, 303, 307, 308):
            to = urljoin(origin + path, headers.get("location", ""))
            nxt = _path(origin, origin + path, to)
            if not nxt:
                raise WebsiteError(f"{urlsplit(origin).hostname} sends visitors to {urlsplit(to).hostname}. Use that address instead.")
            if nxt == path:
                return path, ""
            path = nxt
            continue
        if status in (401, 403):
            raise WebsiteError(f"{urlsplit(origin).hostname} asks for a sign-in, so visitors can't read it either.")
        if status != 200 or "html" not in headers.get("content-type", "").lower():
            return path, ""
        return path, raw.decode("utf-8", errors="replace")
    return path, ""


async def read(origin: str) -> list[dict]:
    """The site's pages: [{url, title, text}], the home page first."""
    home, html = await _page(origin, "/")
    if not html:
        raise WebsiteError(f"{urlsplit(origin).hostname} has no home page Kohda can read.")
    found: dict[str, tuple[str, list[str]]] = {}
    seen = {"/", home}
    todo: list[str] = []

    def keep(path: str, page: str) -> None:
        title, lines, links = text_of(page)
        found[path] = (title, lines)
        for href in links:
            nxt = _path(origin, origin + path, href)
            if nxt and nxt not in seen and len(seen) < MAX_PAGES * 3:
                seen.add(nxt)
                todo.append(nxt)

    keep(home, html)
    try:
        status, _, raw = await request("GET", f"{origin}/sitemap.xml")
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", raw.decode("utf-8", errors="replace"))[:500] if status == 200 else []:
            nxt = _path(origin, origin, loc, any_host=True)
            if nxt and nxt not in seen and len(seen) < MAX_PAGES * 3:
                seen.add(nxt)
                todo.append(nxt)
    except WebsiteError:
        pass

    async def one(path: str) -> tuple[str, str]:
        try:
            return await _page(origin, path)
        except WebsiteError:  # one page behind a sign-in, or that leaves the site
            return path, ""

    try:
        async with asyncio.timeout(SECONDS):
            while todo and len(found) < MAX_PAGES:
                batch, todo[:] = todo[:AT_ONCE], todo[AT_ONCE:]
                for path, page in await asyncio.gather(*map(one, batch)):
                    if page and path not in found and len(found) < MAX_PAGES:
                        keep(path, page)
    except TimeoutError:
        pass  # what was read so far is still right
    pages = tidy(origin, found)
    pages[0]["name"] = name_of(html)
    return pages


def tidy(origin: str, found: dict[str, tuple[str, list[str]]]) -> list[dict]:
    """The menu and footer once, not on every page; each page and all of them within their size."""
    on = Counter(line for _, lines in found.values() for line in set(lines))
    often = {line for line, n in on.items() if len(found) >= 3 and n >= 0.6 * len(found)}
    pages, left = [], SITE_CHARS
    for i, (path, (title, lines)) in enumerate(found.items()):
        text = "\n".join(line for line in lines if i == 0 or line not in often)[: min(PAGE_CHARS, left)]
        if text:
            pages.append({"url": origin + path, "title": title, "text": text})
            left -= len(text)
        if left <= 0:
            break
    if sum(len(p["text"]) for p in pages) < 200:
        raise NoText("The website has almost no text Kohda can read from outside (its pages are drawn only in the browser).")
    return pages


async def deliver(inquiry: dict, values: dict[str, str]) -> None:
    """Hands a visitor's message to the app's own public inquiry form. Raises WebsiteError with why it didn't take it."""
    def fill(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: fill(v) for k, v in x.items()}
        if isinstance(x, list):
            return [fill(v) for v in x]
        # one pass, so words the visitor typed are never read as another placeholder
        return re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), x) if isinstance(x, str) else x

    status, _, raw = await request("POST", inquiry["url"], body=fill(inquiry["body"]), seconds=20)
    if not 200 <= status < 300:
        try:
            said = json.loads(raw)
            why = str(said.get("message") or said.get("error") or "")[:200] if isinstance(said, dict) else ""
        except ValueError:
            why = ""
        raise WebsiteError(f"The app didn't take it (HTTP {status}{f': {why}' if why else ''}).")
