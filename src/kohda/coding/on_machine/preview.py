#!/usr/bin/env python3
"""Draws the finished work for the person who will approve it: each page as a still picture made of its own HTML,
styles and images, without the site's scripts. Kohda shows it on a link that needs no sign-in.

Usage, with the site running on this machine:
  python3 /mnt/session/uploads/preview.py http://localhost:3000                  a website: every page its links lead to
  python3 /mnt/session/uploads/preview.py http://localhost:3000 /pricing /about   only these pages

Runs on the AI's machine (Kohda puts it there with each task). It needs Playwright and Chromium, which are installed.
"""

from __future__ import annotations

import base64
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


def main() -> None:
    if len(sys.argv) < 2 or not re.match(r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/?$", sys.argv[1]):
        sys.exit(__doc__)
    from playwright.sync_api import sync_playwright

    origin = sys.argv[1].rstrip("/")
    todo = [p if p.startswith("/") else f"/{p}" for p in sys.argv[2:]] or ["/"]
    follow, seen, pages, until = len(sys.argv) == 2, set(todo), [], time.monotonic() + SECONDS
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, reduced_motion="no-preference")
        context.route(re.compile(r"/kohda-panel\.js"), lambda r: r.fulfill(content_type="text/javascript", body=STAND_IN))
        files = Files(context.request, origin)
        while todo and len(pages) < MAX_PAGES and time.monotonic() < until:
            path = todo.pop(0)
            page = context.new_page()
            try:
                got = page.goto(origin + path, wait_until="load", timeout=60_000)
                if not got or got.status >= 400:
                    print(f"Skipped {path}: it answers {got.status if got else 'nothing'}")
                    continue
                settle(page)
                drawn = page.evaluate(DRAW)
            except Exception as e:
                print(f"Skipped {path}: {str(e).splitlines()[0]}")
                continue
            finally:
                page.close()
            names = [files.name(u) for u in drawn["assets"]]
            html = re.sub(r"kohda-asset:(\d+):", lambda m, n=names: n[int(m[1])] or "data:,", drawn["html"])
            if len(html) > MAX_HTML:
                print(f"Skipped {path}: the page is too big")
                continue
            pages.append({"path": path, "title": drawn["title"], "html": html, "text": drawn["text"][:20_000], "chat": drawn["chat"]})
            print(f"Drew {path}")
            for link in drawn["links"] if follow else []:
                to = path_of(link, origin)
                if to and to not in seen:
                    seen.add(to)
                    todo.append(to)
        browser.close()
    if not pages:
        sys.exit("No page could be drawn. Is the site running at that address?")
    OUT.write_text(json.dumps({"trees": trees(), "pages": pages, "files": files.kept}))
    print(f"Preview ready: {len(pages)} page(s).")


def settle(page: object) -> None:
    """Everything a person would see after scrolling through: pictures that load late and parts that fade in."""
    def quiet(ms: int) -> None:
        try:
            page.wait_for_load_state("networkidle", timeout=ms)  # type: ignore[attr-defined]
        except Exception:
            pass  # a site that never stops asking (dev servers do)

    quiet(6000)
    tall = page.evaluate("""async () => {
      const rest = (ms) => new Promise((r) => setTimeout(r, ms)), step = innerHeight * 0.7;
      for (let y = 0; y < Math.min(document.documentElement.scrollHeight, 30000); y += step) { scrollTo(0, y); await rest(120); }
      scrollTo(0, 0);
      return document.documentElement.scrollHeight;
    }""")  # type: ignore[attr-defined]
    page.set_viewport_size({"width": WIDTH, "height": max(HEIGHT, min(tall, 12_000))})  # type: ignore[attr-defined]
    page.wait_for_timeout(900)  # type: ignore[attr-defined]
    quiet(3000)


if __name__ == "__main__":
    main()
