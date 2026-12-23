"""dotloop, read-only: the person's profiles, loops, loop details, task lists and contacts (Public API v2, GET only,
like the Hub's dotloop connection)."""

from __future__ import annotations

import re
from typing import Any

from kohda.cloud.connections import DOTLOOP_API
from kohda.connectors.http import ToolError, call, fail, text

ALLOWED = re.compile(r"^/(account|profile|contact|loop-template)(/[A-Za-z0-9_\-]+)*(\?[^#\s]*)?$")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "dotloop_get",
        "description": "Read from the person's dotloop (read-only, as them): a GET on dotloop's Public API v2. Useful "
        "paths: /account · /profile · /profile/{profileId}/loop?batch_size=50&sort=updated:desc · "
        "/profile/{profileId}/loop/{loopId} · /profile/{profileId}/loop/{loopId}/detail · "
        "/profile/{profileId}/loop/{loopId}/participant · /profile/{profileId}/loop/{loopId}/tasklist · "
        "/profile/{profileId}/loop/{loopId}/tasklist/{taskListId}/task · /profile/{profileId}/loop/{loopId}/folder · "
        "/contact?batch_size=50. Start with /account (defaultProfileId).",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path (and query) after https://api-gateway.dotloop.com/public/v2"}},
            "required": ["path"]},
    },
]


async def dotloop_get(caller: Any, args: dict) -> str:
    path = str(args.get("path") or "").strip()
    if not ALLOWED.match(path) or ".." in path:
        raise ToolError("That dotloop path isn't one Kohda reads. Use the paths in dotloop_get's description.")
    res = await call(caller, "dotloop", "GET", f"{DOTLOOP_API}{path}", follow_redirects=True)
    if res.status_code == 404:
        raise ToolError("dotloop says that doesn't exist, or this connection can't see it.")
    if res.status_code != 200:
        raise fail(res, "Reading dotloop")
    return text(res.json())


READS = {"dotloop_get": dotloop_get}
