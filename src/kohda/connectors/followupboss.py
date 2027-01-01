"""Follow Up Boss, with the person's own API key: read their people, notes, tasks and the rest (GET); after
Confirm, add notes, tasks and appointments, update a person, and add a lead (POST /events, the way Follow Up Boss wants new leads: it finds or creates the person, logs the inquiry
and starts their action plans). The same calls as the Hub's Follow Up Boss connection."""

from __future__ import annotations

import re
from typing import Any

from kohda.cloud.connections import FUB_API
from kohda.connectors import rest
from kohda.connectors.http import ToolError, call, fail, text

ALLOWED = re.compile(r"^/(people|notes|events|calls|textMessages|emails|tasks|appointments|deals|users|identity|smartLists|"
                     r"pipelines|stages|actionPlans|customFields|groups|teams)(/\d+)?(\?[^#\s]*)?$")
EMAIL = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
TYPES = ["General Inquiry", "Seller Inquiry", "Property Search", "Visited Open House", "Registration"]

ACTIONS = {
    "Add a note": rest.Action("POST", "/notes", ("personId", "subject", "body"), ("personId", "body")),
    "Change a note": rest.Action("PUT", "/notes/{noteId}", ("subject", "body"), ("body",)),
    "Add a task": rest.Action("POST", "/tasks", ("personId", "name", "type", "dueDate", "dueDateTime", "assignedUserId"),
                              ("personId", "name"), "type: Follow Up, Call, Text, Email, Appointment, Showing, Closing, Open House "
                              "or Thank You. dueDate: YYYY-MM-DD."),
    "Change a task": rest.Action("PUT", "/tasks/{taskId}", ("name", "type", "dueDate", "dueDateTime", "assignedUserId", "isCompleted"),
                                 hint="isCompleted true ticks it off."),
    "Update a person": rest.Action("PUT", "/people/{personId}?mergeTags=true", (
        "firstName", "lastName", "stage", "assignedUserId", "tags", "background", "price"),
        hint="tags are added to the ones they have. stage: a name from /stages."),
    "Add an appointment": rest.Action("POST", "/appointments", ("title", "start", "end", "location", "description", "invitees"),
                                      ("title", "start", "end"), "Times ISO 8601 with offset. invitees: [{personId}] or [{userId}]."),
}

TOOLS: list[dict[str, Any]] = [
    rest.tool("fub_change", "Follow Up Boss", ACTIONS, "For a new lead use fub_add_lead. "),
    {
        "name": "fub_get",
        "description": "Read from the person's Follow Up Boss (as them): a GET on its REST API v1. Useful paths: "
        "/people?sort=-created&limit=25 · /people?name=… / ?email=… / ?phone=… / ?stage=Lead / ?tags=… · /people/{id} · "
        "/notes?personId={id} · /tasks?personId={id}&isCompleted=false · /tasks?assignedTo=… · /events?personId={id} · "
        "/textMessages?personId={id} · /calls?personId={id} · /appointments?personId={id} · /deals?personId={id} · "
        "/smartLists · /stages · /users · /identity. Lists take limit (max 100) and offset.",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path (and query) after https://api.followupboss.com/v1"}},
            "required": ["path"]},
    },
    {
        "name": "fub_add_lead",
        "description": "Add a lead to the person's Follow Up Boss (it matches an existing person by email or phone, so "
        "no duplicates, logs the inquiry and starts their action plans). Nothing happens yet: they see your summary on "
        "a Confirm card. Give an email or a phone.",
        "input_schema": {"type": "object", "properties": {
            "first_name": {"type": "string"}, "last_name": {"type": "string"},
            "email": {"type": "string"}, "phone": {"type": "string"},
            "type": {"type": "string", "enum": TYPES},
            "message": {"type": "string", "description": "What they asked or said"},
            "source": {"type": "string", "description": "Lead source; default Kohda"},
            "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
            "street": {"type": "string"}, "city": {"type": "string"}, "state": {"type": "string"}, "zip": {"type": "string"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["first_name", "summary"]},
    },
]


async def fub_get(caller: Any, args: dict) -> str:
    path = str(args.get("path") or "").strip()
    if not ALLOWED.match(path) or ".." in path:
        raise ToolError("That Follow Up Boss path isn't one Kohda reads. Use the paths in fub_get's description.")
    res = await call(caller, "followupboss", "GET", f"{FUB_API}{path}")
    if res.status_code == 404:
        raise ToolError("Follow Up Boss says that doesn't exist.")
    if res.status_code != 200:
        raise fail(res, "Reading Follow Up Boss")
    return text(res.json())


def _check_lead(args: dict) -> str | None:
    if not str(args.get("first_name") or "").strip():
        return "A lead needs a first name."
    email, phone = str(args.get("email") or "").strip(), str(args.get("phone") or "").strip()
    if not email and not phone:
        return "A lead needs an email or a phone number."
    if email and not EMAIL.match(email):
        return f"{email} isn't an email address."
    if phone and len(re.sub(r"\D", "", phone)) < 7:
        return f"{phone} isn't a phone number."
    if args.get("type") and args["type"] not in TYPES:
        return f"type must be one of: {', '.join(TYPES)}."
    return None


async def fub_add_lead(caller: Any, args: dict) -> tuple[bool, str]:
    person: dict[str, Any] = {"firstName": str(args["first_name"]).strip()}
    if args.get("last_name"):
        person["lastName"] = str(args["last_name"]).strip()
    if args.get("email"):
        person["emails"] = [{"value": str(args["email"]).strip()}]
    if args.get("phone"):
        person["phones"] = [{"value": str(args["phone"]).strip()}]
    if args.get("tags"):
        person["tags"] = [str(t) for t in args["tags"]][:10]
    event: dict[str, Any] = {"source": str(args.get("source") or "Kohda"), "system": "Kohda",
                             "type": args.get("type") or "General Inquiry", "person": person}
    if args.get("message"):
        event["message"] = str(args["message"])
    if args.get("street"):
        event["property"] = {"street": str(args["street"]), **{k: str(args[f]) for k, f in
                             (("city", "city"), ("state", "state"), ("code", "zip")) if args.get(f)}}
    try:
        res = await call(caller, "followupboss", "POST", f"{FUB_API}/events", json=event)
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201, 204):
        return False, str(fail(res, "Adding the lead"))
    body = res.json() if res.content else {}
    who = " ".join(filter(None, [person["firstName"], person.get("lastName")]))
    if res.status_code == 204:
        return True, f"Follow Up Boss took {who} but ignored them (the account's lead flow archives this source)."
    return True, f"Added {who} to Follow Up Boss (person id {body.get('id', '?')})."


READS = {"fub_get": fub_get}
CHANGES = {"fub_add_lead": ("Add a lead to Follow Up Boss", fub_add_lead, _check_lead),
           "fub_change": rest.change("followupboss", lambda: FUB_API, ACTIONS, "Change something in Follow Up Boss")}
