"""Lofty CRM, with the person's own Open API key, read (GET), and after Confirm the changes in ACTIONS
(developer.lofty.com). The Hub's own Lofty connection stays read-only."""

from __future__ import annotations

import re
from typing import Any

from kohda.connectors import rest
from kohda.connectors.http import ToolError, call, fail, text
from kohda.core.config import settings

ALLOWED = re.compile(r"^/v1\.0/[A-Za-z][A-Za-z0-9_\-]*(/[A-Za-z0-9_\-]+)*(\?[^#\s]*)?$")

_LEAD = ("firstName", "lastName", "stage", "source", "leadTypes", "assignedUserId", "streetAddress", "city", "state", "zipCode",
         "birthday", "tagsAdd")
ACTIONS = {
    "Add a note": rest.Action("POST", "/v1.0/notes", ("leadId", "content", "isPin"), ("leadId", "content", "isPin"),
                              "isPin: false unless they ask to pin it. At most 2000 characters."),
    "Change a note": rest.Action("PUT", "/v1.0/notes/{noteId}", ("content", "isPin"), ("content", "isPin")),
    "Add a task or appointment": rest.Action("POST", "/v2.0/tasks", (
        "leadId", "content", "type", "assignedRole", "startAt", "endAt", "timeZoneCode", "address"),
        ("leadId", "content", "type", "assignedRole", "endAt"),
        "type: Call, Text, Email, Appointment or Other. assignedRole: Agent or Assistant. Times ISO 8601 with offset; a "
        "task's endAt is when it is due."),
    "Add a lead": rest.Action("POST", "/v1.0/leads", (*_LEAD, "emails", "phones"), ("firstName",),
                              "emails and phones are lists. Look for the same email or phone first."),
    "Update a lead": rest.Action("PUT", "/v1.0/leads/{leadId}", (*_LEAD, "tagsRemove"), hint="Only the fields that change."),
}

TOOLS: list[dict[str, Any]] = [
    rest.tool("lofty_change", "Lofty CRM", ACTIONS),
    {
        "name": "lofty_get",
        "description": "Read from the person's Lofty CRM (as them): a GET on Lofty's Open API. Useful paths: "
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
CHANGES = {"lofty_change": rest.change("lofty", lambda: settings().lofty_api_url.rstrip("/"), ACTIONS, "Change something in Lofty",
                                       {"X-Error-Status": "true"})}  # without it Lofty says 200 for many refusals
