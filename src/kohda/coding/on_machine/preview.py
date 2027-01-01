#!/usr/bin/env python3
"""Draws the finished work for the person who will approve it: each page as a still picture made of its own HTML,
styles and images, without the site's scripts. Kohda shows it on a link that needs no sign-in.

Usage, with the site running on this machine:
  python3 /mnt/session/uploads/preview.py http://localhost:3000                  a website: every page its links lead to
  python3 /mnt/session/uploads/preview.py http://localhost:3000 /pricing /about   only these pages
  python3 /mnt/session/uploads/preview.py http://localhost:3000 "/team >> Invite"  the page after pressing that button, tab or link

Pages behind a sign-in, with options before the address:
  --answers /tmp/answers.json   made-up answers for what the page asks its server, so it shows as it does for a signed-in
                                person with data, and no server has to run. The first key that fits wins; * fits anything:
                                {"GET /api/me": {"name": "Ann Lee"}, "GET /api/tasks?page=2": [], "/api/tasks*": [{"id": 1}]}
                                It prints what the page asked that has no answer yet.
  --session /tmp/session.json   the cookies and local storage of a signed-in made-up person, for an app that runs here
                                with its server. Playwright's context.storage_state(path=...) writes this file after you
                                signed in on this machine.

Runs on the AI's machine (Kohda puts it there with each task). It needs Playwright and Chromium, which are installed.
"""

from __future__ import annotations

import base64
import fnmatch
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import time
from urllib.parse import urljoin, urlsplit

OUT = pathlib.Path("/tmp/kohda-preview.json")
MAX_PAGES = 25
MAX_BYTES = 12_000_000  # images, fonts and styles of all pages together
MAX_HTML = 3_000_000  # one page
SECONDS = 240  # the whole run
WIDTH, HEIGHT = 1280, 800
TYPES = {"text/css": "css", "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp", "image/avif": "avif",
         "image/svg+xml": "svg", "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico", "font/woff2": "woff2", "font/woff": "woff",
         "font/ttf": "ttf", "font/otf": "otf"}
BY_NAME = {v: k for k, v in reversed(TYPES.items())} | {"jpeg": "image/jpeg"}
CSS_URL = re.compile(r"""url\(\s*(['"]?)(?!data:|#)([^'")]+)\1\s*\)|@import\s+(['"])([^'"]+)\3""")

# Kohda's own script can't load here (no internet). This stands in, and notes how high the website puts the button.
STAND_IN = """(function(){var k=window.KohdaPanel=window.KohdaPanel||{};k.loaded=true;
k.offset=function(n){window.__kohdaOffset=Number(n)||0};k.open=k.close=k.remove=function(){};})();"""

DRAW = r"""() => {
  const assets = [], here = location.origin;
  const asset = (u, base) => {
    try {
      const x = new URL(u, base || document.baseURI);
      if (x.origin !== here) return x.protocol.startsWith("http") ? x.href : u;
      x.hash = "";
      let i = assets.indexOf(x.href);
      if (i < 0) i = assets.push(x.href) - 1;
      return "kohda-asset:" + i + ":";
    } catch { return u; }
  };
  const css = (text, base) => text.replace(/url\(\s*(['"]?)(?!data:|#)([^'")]+)\1\s*\)/g, (_, q, u) => 'url("' + asset(u.trim(), base) + '")');
  const root = document.documentElement, copy = root.cloneNode(true);
  const was = root.querySelectorAll("*"), now = copy.querySelectorAll("*");
  const gone = [];
  now.forEach((el, i) => {
    const from = was[i], tag = el.tagName.toLowerCase();
    for (const a of [...el.attributes]) if (/^on/i.test(a.name) || a.name === "nonce" || a.name === "srcdoc") el.removeAttribute(a.name);
    if (el.hasAttribute("style")) el.setAttribute("style", css(el.getAttribute("style")));
    if (["script", "noscript", "template", "object", "embed", "base"].includes(tag)) return gone.push(el);
    if (tag === "meta" && el.hasAttribute("http-equiv")) return gone.push(el);
    if (tag === "link") {
      if (!/\bstylesheet\b/i.test(el.rel) || from.disabled) return gone.push(el);
      el.removeAttribute("integrity"); el.removeAttribute("crossorigin");
      el.setAttribute("href", asset(from.href));
    } else if (tag === "style") {
      let text = from.textContent;
      try { if (from.sheet && !text.trim()) text = [...from.sheet.cssRules].map((r) => r.cssText).join("\n"); } catch {}
      el.textContent = css(text);
    } else if (tag === "img") {
      let src = from.currentSrc || from.src;
      if (!from.naturalWidth) try {  // an image service that needs the internet: use the picture it stands for
        const real = new URL(src).searchParams.get("url");
        if (real && /^https:/.test(real)) src = real;
      } catch {}
      for (const a of ["srcset", "sizes", "loading", "crossorigin", "integrity"]) el.removeAttribute(a);
      if (src) el.setAttribute("src", src.startsWith("data:") ? src : asset(src));
    } else if (tag === "source") {
      gone.push(el);
    } else if (tag === "video") {
      if (from.poster) el.setAttribute("poster", asset(from.poster));
      for (const a of ["src", "autoplay"]) el.removeAttribute(a);
    } else if (tag === "canvas") {
      try {
        const img = document.createElement("img");
        for (const a of ["class", "id", "style"]) if (el.hasAttribute(a)) img.setAttribute(a, el.getAttribute(a));
        const box = from.getBoundingClientRect();
        img.width = box.width; img.height = box.height;
        img.src = from.toDataURL("image/webp", 0.8);
        el.replaceWith(img);
      } catch {}
    } else if (tag === "iframe") {
      const box = from.getBoundingClientRect(), div = document.createElement("div");
      div.setAttribute("style", "width:" + box.width + "px;max-width:100%;height:" + box.height + "px;background:#8882");
      el.replaceWith(div);
    } else if (tag === "a" || tag === "area") {
      const href = from.getAttribute("href");
      if (href !== null) {
        const to = new URL(from.href || href, location.href);
        el.setAttribute("data-kohda-href", to.origin === here ? to.pathname + to.search + to.hash : to.href);
        el.setAttribute("href", "javascript:void(0)");
      }
      for (const a of ["target", "ping", "download"]) el.removeAttribute(a);
    } else if (tag === "form") {
      el.removeAttribute("action");
    } else if (tag === "image" || tag === "use") {
      for (const a of ["href", "xlink:href"]) {
        const v = el.getAttribute(a);
        if (v && !v.startsWith("#") && !v.startsWith("data:")) el.setAttribute(a, tag === "use" ? v : asset(v));
      }
    }
  });
  gone.forEach((el) => el.remove());
  for (const sheet of document.adoptedStyleSheets || []) {
    const style = document.createElement("style");
    style.textContent = css([...sheet.cssRules].map((r) => r.cssText).join("\n"));
    copy.querySelector("head").append(style);
  }
  const tag = document.querySelector("script[data-visitors], script[data-panel]");
  return {
    html: "<!doctype html>\n" + copy.outerHTML, assets, title: document.title, text: document.body.innerText,
    links: [...document.querySelectorAll("a[href]")].map((a) => a.href),
    chat: tag ? { kind: tag.dataset.visitors ? "visitors" : "panel", id: tag.dataset.visitors || tag.dataset.panel,
                  offset: window.__kohdaOffset ?? 20 } : null,
  };
}"""


def trees() -> dict[str, str]:
    """What the code is now, so submit.py can tell when a preview is older than the work."""
    found = {}
    for git in sorted(pathlib.Path("/workspace").glob("*/.git")):
        path = str(git.parent)
        subprocess.run(["git", "-C", path, "add", "-A"], capture_output=True)
        found[path] = subprocess.run(["git", "-C", path, "write-tree"], capture_output=True, text=True).stdout.strip()
    return found


class Files:
    """The pages' images, fonts and styles, each once."""

    def __init__(self, request: object, origin: str):
        self.request, self.origin = request, origin
        self.names: dict[str, str] = {}
        self.kept: dict[str, dict] = {}
        self.size = 0

    def name(self, url: str, depth: int = 0) -> str:
        if url in self.names:
            return self.names[url]
        self.names[url] = ""  # a style that imports itself
        try:
            res = self.request.get(url, timeout=15_000)  # type: ignore[attr-defined]
            body, kind = (res.body(), res.headers.get("content-type", "").split(";")[0].strip().lower()) if res.ok else (b"", "")
        except Exception as e:
            print(f"Left out {url}: {str(e).splitlines()[0]}")
            return ""
        if kind not in TYPES:
            kind = BY_NAME.get(urlsplit(url).path.rsplit(".", 1)[-1].lower(), "")
        if not body or not kind:
            return ""
        if kind == "text/css" and depth < 5:
            body = self.css(body.decode("utf-8", errors="replace"), url, depth).encode()
        if self.size + len(body) > MAX_BYTES:
            print(f"Left out {url}: the preview is full")
            return ""
        name = f"{hashlib.sha256(body).hexdigest()[:16]}.{TYPES[kind]}"
        if name not in self.kept:
            self.size += len(body)
            self.kept[name] = {"type": kind, "data": base64.b64encode(body).decode()}
        self.names[url] = name
        return name

    def css(self, text: str, base: str, depth: int) -> str:
        def swap(m: re.Match) -> str:
            to = urljoin(base, (m[2] or m[4]).strip())
            if to.startswith(self.origin + "/"):
                to = self.name(to.partition("#")[0], depth + 1)
            return f'@import "{to}"' if m[4] else f'url("{to}")'

        return CSS_URL.sub(swap, text)


def path_of(url: str, origin: str) -> str | None:
    u = urlsplit(url)
    if f"{u.scheme}://{u.netloc}" != origin or re.search(r"\.(?!html?$)[a-z0-9]{2,5}$", u.path, re.IGNORECASE) or u.path.startswith("/api/"):
        return None
    return u.path.rstrip("/") or "/"


class Answers:
    """Stands in for the app's server: answers what the pages ask with made-up data from a file."""

    def __init__(self, known: dict[str, object]):
        self.known = [(*(k.split(" ", 1) if re.match(r"[A-Z]+ ", k) else ("GET", k)), v) for k, v in known.items()]
        self.asked: set[str] = set()  # without an answer

    def find(self, method: str, url: str) -> tuple[bool, object]:
        u = urlsplit(url)
        for m, want, body in self.known:
            have = f"{u.path}?{u.query}" if "?" in want else u.path
            # only * is special: [ and ? are ordinary in addresses
            if m == method and fnmatch.fnmatchcase(have, want.replace("[", "[[]").replace("?", "[?]")):
                return True, body
        return False, None

    def route(self, route: object) -> None:
        req = route.request  # type: ignore[attr-defined]
        found, body = self.find(req.method, req.url)
        if found:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body), headers={  # type: ignore[attr-defined]
                "access-control-allow-origin": req.headers.get("origin", "*"), "access-control-allow-credentials": "true"})
            return
        if req.resource_type in ("fetch", "xhr", "eventsource"):
            u = urlsplit(req.url)
            self.asked.add(f"{req.method} {u.path}{'?' + u.query if u.query else ''}")
        route.fallback()  # type: ignore[attr-defined]


def options(args: list[str]) -> tuple[dict[str, pathlib.Path], list[str]]:
    found: dict[str, pathlib.Path] = {}
    while len(args) > 1 and args[0] in ("--answers", "--session"):
        found[args[0]] = pathlib.Path(args[1])
        if not found[args[0]].is_file():
            sys.exit(f"{args[1]} isn't there.")
        args = args[2:]
    return found, args


def press(page: object, name: str) -> None:
    """The button, tab or link with this name (its exact name first)."""
    for exact in (True, False):
        for role in ("button", "tab", "link", "menuitem"):
            found = page.get_by_role(role, name=name, exact=exact)  # type: ignore[attr-defined]
            for i in range(min(found.count(), 20)):
                if found.nth(i).is_visible():
                    if not found.nth(i).is_enabled():
                        raise LookupError(f'"{name}" is switched off on this page')
                    found.nth(i).click(timeout=10_000)
                    page.wait_for_timeout(800)  # type: ignore[attr-defined]
                    return
    raise LookupError(f'there is no button, tab or link named "{name}"')


def main() -> None:
    given, args = options(sys.argv[1:])
    if not args or not re.match(r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/?$", args[0]):
        sys.exit(__doc__)
    try:
        answers = Answers(json.loads(given["--answers"].read_text())) if "--answers" in given else None
        session = json.loads(given["--session"].read_text()) if "--session" in given else None
    except (ValueError, AttributeError) as e:
        sys.exit(f"That file isn't the JSON this needs: {e}\n{__doc__}")
    from playwright.sync_api import sync_playwright

    origin = args[0].rstrip("/")
    todo = [p if p.startswith("/") else f"/{p}" for p in args[1:]] or ["/"]
    follow, seen, pages, until = len(args) == 1, set(todo), [], time.monotonic() + SECONDS
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, reduced_motion="no-preference",
                                      service_workers="block", **({"storage_state": session} if session else {}))
        if answers:
            context.route("**/*", answers.route)
        context.route(re.compile(r"/kohda-panel\.js"), lambda r: r.fulfill(content_type="text/javascript", body=STAND_IN))
        files = Files(context.request, origin)
        while todo and len(pages) < MAX_PAGES and time.monotonic() < until:
            want = todo.pop(0)
            path, *steps = [x.strip() for x in want.split(">>")]
            page = context.new_page()
            try:
                got = page.goto(origin + path, wait_until="load", timeout=60_000)
                if not got or got.status >= 400:
                    print(f"Skipped {want}: it answers {got.status if got else 'nothing'}")
                    continue
                if steps:
                    quiet(page, 6000)
                for name in steps:
                    press(page, name)
                settle(page, scroll=not steps)
                drawn = page.evaluate(DRAW)
                landed = urlsplit(page.url).path.rstrip("/") or "/"
            except Exception as e:
                print(f"Skipped {want}: {str(e).splitlines()[0]}")
                continue
            finally:
                page.close()
            names = [files.name(u) for u in drawn["assets"]]
            html = re.sub(r"kohda-asset:(\d+):", lambda m, n=names: n[int(m[1])] or "data:,", drawn["html"])
            if len(html) > MAX_HTML:
                print(f"Skipped {want}: the page is too big")
                continue
            pages.append({"path": " › ".join([path, *steps]), "title": drawn["title"], "html": html, "text": drawn["text"][:20_000],
                          "chat": drawn["chat"], "sample": bool(answers)})
            moved = f" (it went to {landed})" if landed != (urlsplit(path).path.rstrip("/") or "/") else ""
            print(f"Drew {want}{moved}. It says: {' '.join(drawn['text'].split())[:200]}")
            for link in drawn["links"] if follow else []:
                to = path_of(link, origin)
                if to and to not in seen:
                    seen.add(to)
                    todo.append(to)
        browser.close()
    if answers and answers.asked:
        print("No answer in the file for:\n  " + "\n  ".join(sorted(answers.asked)[:40]))
    if not pages:
        sys.exit("No page could be drawn. Is the site running at that address?")
    OUT.write_text(json.dumps({"trees": trees(), "pages": pages, "files": files.kept}))
    print(f"Preview ready: {len(pages)} page(s). Read what each says above: a sign-in, an error, an empty list or a spinner is no use "
          "to the person who approves.")


def quiet(page: object, ms: int) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=ms)  # type: ignore[attr-defined]
    except Exception:
        pass  # a site that never stops asking (dev servers do)


def settle(page: object, *, scroll: bool = True) -> None:
    """Everything a person would see after scrolling through: pictures that load late and parts that fade in."""
    quiet(page, 6000)
    if not scroll:  # a button was pressed: scrolling or a new size would close its menu
        page.wait_for_timeout(600)  # type: ignore[attr-defined]
        return
    tall = page.evaluate("""async () => {
      const rest = (ms) => new Promise((r) => setTimeout(r, ms)), step = innerHeight * 0.7;
      for (let y = 0; y < Math.min(document.documentElement.scrollHeight, 30000); y += step) { scrollTo(0, y); await rest(120); }
      scrollTo(0, 0);
      return document.documentElement.scrollHeight;
    }""")  # type: ignore[attr-defined]
    page.set_viewport_size({"width": WIDTH, "height": max(HEIGHT, min(tall, 12_000))})  # type: ignore[attr-defined]
    page.wait_for_timeout(900)  # type: ignore[attr-defined]
    quiet(page, 3000)


if __name__ == "__main__":
    main()
