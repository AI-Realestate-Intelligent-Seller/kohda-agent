"""The web app from the same address as the API, so one service (Render) can run all of standalone Kohda.

KOHDA_WEB_DIR names the built web app (web/dist; the Dockerfile builds it). Then, on this address:
  /api/…                the API, as the web app calls it (Vite does the same locally, and Vercel when the web app is there)
  the web app's pages   index.html: the app reads the address itself
  its files             /assets/…, /kohda-panel.js, /favicon.svg
  anything else         the API without /api, as before: Slack's calls, sign-in callbacks, /health, Vercel's forwarding
Without KOHDA_WEB_DIR nothing changes. Set KOHDA_WEB_URL to this address, and KOHDA_PUBLIC_URL to it with /api."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from starlette.responses import FileResponse
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger("kohda.cloud")
# web/src/app/router.tsx (tests/cloud/test_web_app.py compares them)
PAGE = re.compile(r"^/(sign-in|sign-up|forgot-password|terms|privacy|welcome|connect-app|panel/[^/]+|visit/[^/]+|share/[^/]+|preview/[^/]+|join/[^/]+|w(/.*)?)?/?$")
FOREVER = "public, max-age=31536000, immutable"  # their names change with their content


class WebApp:
    """Outside every other middleware: a page or a file never reaches the API."""

    def __init__(self, app: ASGIApp, folder: str):
        root = Path(folder)
        self.app = app
        self.index = root / "index.html"
        if not self.index.is_file():
            raise RuntimeError(f"KOHDA_WEB_DIR={folder} has no index.html: build the web app first (npm run build in web/).")
        self.files = {"/" + f.relative_to(root).as_posix(): f for f in root.rglob("*") if f.is_file() and f != self.index}
        log.info("the web app is served here too: %d files from %s", len(self.files), folder)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path: str = scope["path"]
        if path.startswith("/api/"):
            raw = scope.get("raw_path")
            return await self.app({**scope, "path": path[4:], **({"raw_path": raw[4:]} if raw else {})}, receive, send)
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            if found := self.files.get(path):
                cache = FOREVER if path.startswith("/assets/") else "no-cache"
                return await FileResponse(found, headers={"Cache-Control": cache})(scope, receive, send)
            if PAGE.match(path):
                return await FileResponse(self.index, headers={"Cache-Control": "no-cache"})(scope, receive, send)
        await self.app(scope, receive, send)
