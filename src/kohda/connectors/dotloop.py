"""dotloop (Public API v2): read the person's profiles, loops, loop details, task lists and contacts (GET), and after
Confirm the changes in ACTIONS. Kohda's dotloop API client needs the loop:write and contact:write scopes for those."""

from __future__ import annotations

import re
from typing import Any

from kohda.cloud.connections import DOTLOOP_API
from kohda.connectors import rest
from kohda.connectors.http import ToolError, call, fail, text

ALLOWED = re.compile(r"^/(account|profile|contact|loop-template)(/[A-Za-z0-9_\-]+)*(\?[^#\s]*)?$")

_CONTACT = ("firstName", "lastName", "email", "home", "office", "address", "city", "state", "zipCode", "country")
ACTIONS = {
    "Create a loop": rest.Action("POST", "/loop-it?profile_id={profileId}", (
        "name", "transactionType", "status", "streetName", "streetNumber", "unit", "city", "state", "zipCode", "county", "country",
        "participants", "templateId"), ("name", "transactionType", "status"),
        "transactionType such as LISTING_FOR_SALE or PURCHASE_OFFER; status such as PRE_LISTING, ACTIVE_LISTING, PRE_OFFER or "
        "UNDER_CONTRACT. participants: [{fullName, email, role}]."),
    "Change a loop": rest.Action("PATCH", "/profile/{profileId}/loop/{loopId}", ("name", "status", "transactionType")),
    "Change a loop's details": rest.Action("PATCH", "/profile/{profileId}/loop/{loopId}/detail", (),
                                           hint='Sections as /detail gives them, e.g. {"Financials": {"Purchase/Sale Price": "342342"}}.'),
    "Add a participant": rest.Action("POST", "/profile/{profileId}/loop/{loopId}/participant", ("fullName", "email", "role"),
                                     ("fullName", "role"), "role such as BUYER, SELLER, LISTING_AGENT or BUYING_AGENT."),
    "Add a contact": rest.Action("POST", "/contact", _CONTACT, ("firstName",)),
    "Change a contact": rest.Action("PATCH", "/contact/{contactId}", _CONTACT),
}

TOOLS: list[dict[str, Any]] = [
    rest.tool("dotloop_change", "dotloop", ACTIONS),
    {
        "name": "dotloop_get",
        "description": "Read from the person's dotloop (as them): a GET on dotloop's Public API v2. Useful "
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
CHANGES = {"dotloop_change": rest.change("dotloop", lambda: DOTLOOP_API, ACTIONS, "Change something in dotloop")}
