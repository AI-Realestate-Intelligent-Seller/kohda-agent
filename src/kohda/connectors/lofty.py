"""Lofty CRM, with the person's own Open API key, read-only (GET only, like the Hub's Lofty connection)."""

from __future__ import annotations

import re
from typing import Any

from kohda.connectors.http import ToolError, call, fail, text
from kohda.core.config import settings

ALLOWED = re.compile(r"^/v1\.0/[A-Za-z][A-Za-z0-9_\-]*(/[A-Za-z0-9_\-]+)*(\?[^#\s]*)?$")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "lofty_get",
        "description": "Read from the person's Lofty CRM (read-only, as them): a GET on Lofty's Open API. Useful paths: "
        "/v1.0/leads?limit=25 · /v1.0/leads?email=… · /v1.0/leads?phone=… (10 digits) · /v1.0/leads/{leadId} · "
        "/v1.0/members?limit=100. Search results carry leadId.",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path (and query) after Lofty's API address, starting /v1.0/"}},
            "required": ["path"]},
    },
]


async def lofty_get(caller: Any, args: dict) -> str:
    path = str(args.get("path") or "").strip()
    if not ALLOWED.match(path) or ".." in path:
        raise ToolError("That Lofty path isn't one Kohda reads. Use a /v1.0/… path from lofty_get's description.")
    res = await call(caller, "lofty", "GET", f"{settings().lofty_api_url.rstrip('/')}{path}")
    if res.status_code == 404:
        raise ToolError("Lofty says that doesn't exist.")
    if res.status_code != 200:
        raise fail(res, "Reading Lofty")
    return text(res.json())


READS = {"lofty_get": lofty_get}
