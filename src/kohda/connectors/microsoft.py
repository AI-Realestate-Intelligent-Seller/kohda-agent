"""Microsoft, through Microsoft Graph: Outlook Mail (search and read; write a draft or send after Confirm), Outlook
Calendar (read events; add one after Confirm) and OneDrive (find, list and read files). Each is its own connected app
(cloud/connections.APPS) on the person's Microsoft account, personal or work/school.

Another Microsoft app (To Do, Teams…) is an entry in cloud/connections.APPS with its scopes, and its tools here: their
definitions in TOOLS, the functions in READS or CHANGES, and the app in APP_OF."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from kohda.attachments import files
from kohda.connectors.google import EMAIL
from kohda.connectors.http import ToolError, call, fail, text

GRAPH = "https://graph.microsoft.com/v1.0"
MAX_FILE = 10 * 1024 * 1024
MAIL_ID = re.compile(r"^[A-Za-z0-9_=+/-]{10,512}$")
ITEM_ID = re.compile(r"^[A-Za-z0-9!_.-]{5,200}$")
PLAIN = {"Prefer": 'outlook.body-content-type="text"'}

_MAIL_FIELDS = {
    "to": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20},
    "cc": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
    "subject": {"type": "string", "description": "Left out of a reply: it keeps the thread's subject"},
    "body": {"type": "string", "description": "Plain text"},
    "reply_to": {"type": "string", "description": "To reply in a thread: the id of the email answered (from outlook_search)"},
    "summary": {"type": "string", "description": "One plain sentence for the Confirm card"},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "outlook_search",
        "description": "Search the person's Outlook email (Microsoft 365 or Outlook.com). Words, or Outlook's search "
        "words (from:, to:, subject:, hasattachments:true, received>=2026-01-01); leave the query out for the newest. Gives "
        "sender, subject, date and a preview of each; read one with outlook_read.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}, "unread": {"type": "boolean", "description": "Only unread email"},
            "max": {"type": "integer", "minimum": 1, "maximum": 25}}},
    },
    {
        "name": "outlook_read",
        "description": "Read one Outlook email (its id from outlook_search): headers and the text of the message.",
        "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    },
    {
        "name": "outlook_draft",
        "description": "Write an email as a draft in the person's Outlook (it is NOT sent: they send it from Outlook). "
        "Nothing happens yet: they see your summary on a Confirm card. To reply in a thread, give reply_to.",
        "input_schema": {"type": "object", "properties": _MAIL_FIELDS, "required": ["to", "body", "summary"]},
    },
    {
        "name": "outlook_send",
        "description": "Send an email from the person's Outlook. Only when they clearly asked to send it (otherwise "
        "write a draft). Nothing happens yet: they see your summary on a Confirm card, with who it goes to. To reply in a "
        "thread, give reply_to.",
        "input_schema": {"type": "object", "properties": _MAIL_FIELDS, "required": ["to", "body", "summary"]},
    },
    {
        "name": "outlook_events",
        "description": "The person's Outlook Calendar events (their main calendar) between two times, optionally "
        "matching words. Times are ISO 8601 with their offset (e.g. 2026-12-24T00:00:00+05:00); default: the next 7 days. "
        "Event times come back in UTC.",
        "input_schema": {"type": "object", "properties": {
            "start": {"type": "string"}, "end": {"type": "string"},
            "query": {"type": "string", "description": "Words to match in the title or place"},
            "max": {"type": "integer", "minimum": 1, "maximum": 50}}},
    },
    {
        "name": "outlook_add_event",
        "description": "Add an event to the person's Outlook Calendar. Nothing happens yet: they see your summary on a "
        "Confirm card. Times are ISO 8601 with their offset; for an all-day event give dates (YYYY-MM-DD) instead. Guests get "
        "Outlook's invitation only if you list them.",
        "input_schema": {"type": "object", "properties": {
            "title": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
            "location": {"type": "string"}, "description": {"type": "string"},
            "guests": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["title", "start", "end", "summary"]},
    },
    {
        "name": "onedrive_search",
        "description": "Find files in the person's OneDrive by words in their name or text. Gives id, name, type, last "
        "change and link; read one with onedrive_read.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}, "max": {"type": "integer", "minimum": 1, "maximum": 30}}, "required": ["query"]},
    },
    {
        "name": "onedrive_list",
        "description": "List what is in a OneDrive folder (its id from onedrive_search or onedrive_list); leave the id "
        "out for the top folder.",
        "input_schema": {"type": "object", "properties": {
            "folder_id": {"type": "string"}, "max": {"type": "integer", "minimum": 1, "maximum": 100}}},
    },
    {
        "name": "onedrive_read",
        "description": "Read a OneDrive file's text (its id from onedrive_search or onedrive_list): Word, Excel, PDF, "
        "CSV and text files.",
        "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    },
]


def _limit(args: dict, default: int, most: int) -> str:
    return str(max(1, min(int(args.get("max") or default), most)))


def _who(people: Any) -> list[dict]:
    return [{"emailAddress": {"address": str(p)}} for p in people or []]


def _address(person: dict | None) -> str | None:
    found = (person or {}).get("emailAddress") or {}
    name, address = found.get("name"), found.get("address")
    return f"{name} <{address}>" if name and address and name != address else address or name


# ---------------------------------------------------------------- Outlook Mail


async def outlook_search(caller: Any, args: dict) -> str:
    words = str(args.get("query") or "").replace('"', " ").replace("\\", " ").strip()[:500]
    params = {"$top": _limit(args, 10, 25),
              "$select": "id,conversationId,from,toRecipients,subject,receivedDateTime,bodyPreview,isRead"}
    if words:  # Graph won't sort a search, or filter it: unread goes in the search words
        params["$search"] = f'"{words}{" isread:false" if args.get("unread") else ""}"'
    else:
        params["$orderby"] = "receivedDateTime desc"
        if args.get("unread"):
            params["$filter"] = "isRead eq false"
    res = await call(caller, "outlook_mail", "GET", f"{GRAPH}/me/messages", account=args.get("account"), params=params)
    if res.status_code != 200:
        raise fail(res, "Searching Outlook")
    found = [{"id": m.get("id"), "thread_id": m.get("conversationId"), "from": _address(m.get("from")),
              "to": ", ".join(filter(None, map(_address, m.get("toRecipients") or []))) or None,
              "subject": m.get("subject"), "date": m.get("receivedDateTime"), "preview": m.get("bodyPreview"),
              "unread": m.get("isRead") is False} for m in res.json().get("value", [])]
    return text(found) if found else "No emails match."


def _mail_id(args: dict, key: str = "id") -> str:
    mid = str(args.get(key) or "").strip()
    if not MAIL_ID.match(mid):
        raise ToolError("Give an email id from outlook_search.")
    return quote(mid, safe="")


async def outlook_read(caller: Any, args: dict) -> str:
    mid = _mail_id(args)
    res = await call(caller, "outlook_mail", "GET", f"{GRAPH}/me/messages/{mid}", account=args.get("account"), headers=PLAIN,
                     params={"$select": "subject,from,toRecipients,ccRecipients,receivedDateTime,body,conversationId,webLink"})
    if res.status_code != 200:
        raise fail(res, "Reading the email")
    m = res.json()
    return text({"from": _address(m.get("from")),
                 "to": ", ".join(filter(None, map(_address, m.get("toRecipients") or []))) or None,
                 "cc": ", ".join(filter(None, map(_address, m.get("ccRecipients") or []))) or None,
                 "subject": m.get("subject"), "date": m.get("receivedDateTime"), "thread_id": m.get("conversationId"),
                 "link": m.get("webLink"), "text": str((m.get("body") or {}).get("content") or "").strip()})


def _check_mail(args: dict) -> str | None:
    people = [*(args.get("to") or []), *(args.get("cc") or [])]
    if not args.get("to"):
        return "Say who the email is to."
    bad = [p for p in people if not EMAIL.match(str(p))]
    if bad:
        return f"Not email addresses: {', '.join(map(str, bad))}."
    if not str(args.get("body") or "").strip():
        return "Give the email a body."
    if not args.get("reply_to") and not str(args.get("subject") or "").strip():
        return "Give the email a subject."
    if args.get("reply_to") and not MAIL_ID.match(str(args["reply_to"]).strip()):
        return "reply_to must be an email id from outlook_search."
    return None


def _message(args: dict) -> dict:
    return {"toRecipients": _who(args.get("to")), **({"ccRecipients": _who(args["cc"])} if args.get("cc") else {})}


async def outlook_draft(caller: Any, args: dict) -> tuple[bool, str]:
    body = str(args["body"])[:50_000]
    try:
        if args.get("reply_to"):  # a reply draft in the thread, with the person's words on top
            url = f"{GRAPH}/me/messages/{_mail_id(args, 'reply_to')}/createReply"
            res = await call(caller, "outlook_mail", "POST", url, account=args.get("account"),
                             json={"message": _message(args), "comment": body})
        else:
            res = await call(caller, "outlook_mail", "POST", f"{GRAPH}/me/messages", account=args.get("account"), json={
                **_message(args), "subject": str(args["subject"])[:300], "body": {"contentType": "Text", "content": body}})
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201):
        return False, str(fail(res, "Saving the draft"))
    made = res.json()
    return True, text({"draft": made.get("id"), "to": ", ".join(map(str, args["to"])), "subject": made.get("subject"),
                       "open": made.get("webLink")})


async def outlook_send(caller: Any, args: dict) -> tuple[bool, str]:
    body = str(args["body"])[:50_000]
    try:
        if args.get("reply_to"):
            url = f"{GRAPH}/me/messages/{_mail_id(args, 'reply_to')}/reply"
            res = await call(caller, "outlook_mail", "POST", url, account=args.get("account"),
                             json={"message": _message(args), "comment": body})
        else:
            res = await call(caller, "outlook_mail", "POST", f"{GRAPH}/me/sendMail", account=args.get("account"), json={
                "message": {**_message(args), "subject": str(args["subject"])[:300],
                            "body": {"contentType": "Text", "content": body}}, "saveToSentItems": True})
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 202):
        return False, str(fail(res, "Sending the email"))
    return True, text({"sent": True, "to": ", ".join(map(str, args["to"])),
                       "subject": args.get("subject") or "(the thread's subject)"})


# ---------------------------------------------------------------- Outlook Calendar


def _moment(value: str) -> datetime | date:
    v = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return date.fromisoformat(v)
    try:
        moment = datetime.fromisoformat(v)
    except ValueError as e:
        raise ToolError(f"'{value}' isn't a date or time Kohda can read. Use ISO 8601, e.g. 2026-12-24T15:00:00+05:00.") from e
    if moment.tzinfo is None:
        raise ToolError(f"'{value}' needs its offset, e.g. 2026-12-24T15:00:00+05:00.")
    return moment


def _iso(value: str | None, default: datetime) -> str:
    if not value:
        return default.isoformat()
    moment = _moment(value)
    if not isinstance(moment, datetime):
        moment = datetime(moment.year, moment.month, moment.day, tzinfo=UTC)
    return moment.isoformat()


async def outlook_events(caller: Any, args: dict) -> str:
    begin = datetime.now(UTC)
    params = {"startDateTime": _iso(args.get("start"), begin), "endDateTime": _iso(args.get("end"), begin + timedelta(days=7)),
              "$top": _limit(args, 25, 50), "$orderby": "start/dateTime",
              "$select": "id,subject,start,end,location,attendees,webLink,isAllDay"}
    res = await call(caller, "outlook_calendar", "GET", f"{GRAPH}/me/calendarView", account=args.get("account"),
                     params=params, headers={"Prefer": 'outlook.timezone="UTC"'})
    if res.status_code != 200:
        raise fail(res, "Reading the calendar")
    words = str(args.get("query") or "").lower().split()
    events = [{"id": e.get("id"), "title": e.get("subject") or "(no title)", "start": e.get("start") or {},
               "end": e.get("end") or {}, "allDay": e.get("isAllDay") or None,
               "location": (e.get("location") or {}).get("displayName") or None,
               "guests": [a.get("emailAddress", {}).get("address") for a in e.get("attendees") or []][:20] or None,
               "link": e.get("webLink")} for e in res.json().get("value", [])]
    if words:  # Graph can't search a calendar view: match the words here
        events = [e for e in events if all(w in f"{e['title']} {e['location'] or ''}".lower() for w in words)]
    return text({"timeZone": "UTC", "events": events} if events else "No events in that time.")


def _check_event(args: dict) -> str | None:
    if not str(args.get("title") or "").strip():
        return "Give the event a title."
    try:
        start, end = _moment(str(args.get("start") or "")), _moment(str(args.get("end") or ""))
    except ToolError as e:
        return str(e)
    if isinstance(start, datetime) != isinstance(end, datetime):
        return "Give both start and end as dates (an all-day event) or both as times."
    if end < start:
        return "The event ends before it starts."
    bad = [g for g in args.get("guests") or [] if not EMAIL.match(str(g))]
    return f"Not email addresses: {', '.join(map(str, bad))}." if bad else None


def _when(moment: datetime | date) -> dict[str, str]:
    if isinstance(moment, datetime):
        return {"dateTime": moment.astimezone(UTC).replace(tzinfo=None).isoformat(), "timeZone": "UTC"}
    return {"dateTime": f"{moment.isoformat()}T00:00:00", "timeZone": "UTC"}


async def outlook_add_event(caller: Any, args: dict) -> tuple[bool, str]:
    start, end = _moment(str(args["start"])), _moment(str(args["end"]))
    all_day = not isinstance(start, datetime)
    if all_day and end <= start:  # Outlook's all-day end is the day after
        end = start + timedelta(days=1)
    guests = [str(g) for g in args.get("guests") or []]
    body = {"subject": str(args["title"])[:300], "start": _when(start), "end": _when(end), "isAllDay": all_day,
            **({"location": {"displayName": str(args["location"])[:500]}} if args.get("location") else {}),
            **({"body": {"contentType": "Text", "content": str(args["description"])[:8000]}} if args.get("description") else {}),
            **({"attendees": [{"emailAddress": {"address": g}, "type": "required"} for g in guests]} if guests else {})}
    try:
        res = await call(caller, "outlook_calendar", "POST", f"{GRAPH}/me/events", account=args.get("account"), json=body)
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201):
        return False, str(fail(res, "Adding the event"))
    made = res.json()
    return True, text({"added": made.get("subject"), "start": made.get("start"), "link": made.get("webLink")})


# ---------------------------------------------------------------- OneDrive

_ITEM_FIELDS = "id,name,size,file,folder,lastModifiedDateTime,webUrl"


def _item(i: dict) -> dict:
    return {"id": i.get("id"), "name": i.get("name"),
            "type": "folder" if i.get("folder") is not None else (i.get("file") or {}).get("mimeType") or "file",
            "modified": i.get("lastModifiedDateTime"), "size": i.get("size"), "link": i.get("webUrl")}


def _item_id(value: Any, what: str) -> str:
    iid = str(value or "").strip()
    if not ITEM_ID.match(iid):
        raise ToolError(f"Give a {what} id from onedrive_search or onedrive_list.")
    return quote(iid, safe="")


async def onedrive_search(caller: Any, args: dict) -> str:
    words = str(args.get("query") or "").replace("\\", " ").strip()[:200]
    if not words:
        raise ToolError("Say what to look for.")
    q = quote(words.replace("'", "''"), safe="")  # a quote inside q='…' is doubled
    url = f"{GRAPH}/me/drive/root/search(q='{q}')"
    res = await call(caller, "onedrive", "GET", url, account=args.get("account"),
                     params={"$top": _limit(args, 10, 30), "$select": _ITEM_FIELDS})
    if res.status_code != 200:
        raise fail(res, "Searching OneDrive")
    found = [_item(i) for i in res.json().get("value", [])]
    return text(found) if found else "No files match."


async def onedrive_list(caller: Any, args: dict) -> str:
    where = f"items/{_item_id(args['folder_id'], 'folder')}" if args.get("folder_id") else "root"
    res = await call(caller, "onedrive", "GET", f"{GRAPH}/me/drive/{where}/children", account=args.get("account"),
                     params={"$top": _limit(args, 50, 100), "$select": _ITEM_FIELDS})
    if res.status_code != 200:
        raise fail(res, "Listing the folder")
    found = [_item(i) for i in res.json().get("value", [])]
    return text(found) if found else "The folder is empty."


async def onedrive_read(caller: Any, args: dict) -> str:
    iid = _item_id(args.get("id"), "file")
    res = await call(caller, "onedrive", "GET", f"{GRAPH}/me/drive/items/{iid}", account=args.get("account"),
                     params={"$select": "id,name,size,file,folder"})
    if res.status_code != 200:
        raise fail(res, "Opening the file")
    meta = res.json()
    name, mime = meta.get("name", "file"), (meta.get("file") or {}).get("mimeType", "")
    if meta.get("folder") is not None:
        return f"{name} is a folder: list it with onedrive_list."
    how = files.kind({"name": name, "mimeType": mime})
    if not how:
        return f"{name} is a {mime or 'file'} Kohda can't read as text."
    if int(meta.get("size") or 0) > MAX_FILE:
        return f"{name} is too big to read here (over 10 MB)."
    got = await call(caller, "onedrive", "GET", f"{GRAPH}/me/drive/items/{iid}/content", account=args.get("account"),
                     follow_redirects=True)  # to a download address of its own
    if got.status_code != 200:
        raise fail(got, "Reading the file")
    words = await asyncio.to_thread(files.extract, how, got.content[:MAX_FILE])
    return text(f"# {name}\n\n{words}")


READS = {"outlook_search": outlook_search, "outlook_read": outlook_read, "outlook_events": outlook_events,
         "onedrive_search": onedrive_search, "onedrive_list": onedrive_list, "onedrive_read": onedrive_read}
CHANGES = {"outlook_draft": ("Write an Outlook draft", outlook_draft, _check_mail),
           "outlook_send": ("Send an email", outlook_send, _check_mail),
           "outlook_add_event": ("Add an Outlook Calendar event", outlook_add_event, _check_event)}
APP_OF = {"outlook_search": "outlook_mail", "outlook_read": "outlook_mail", "outlook_draft": "outlook_mail",
          "outlook_send": "outlook_mail", "outlook_events": "outlook_calendar", "outlook_add_event": "outlook_calendar",
          "onedrive_search": "onedrive", "onedrive_list": "onedrive", "onedrive_read": "onedrive"}


def tools_for(app: str) -> list[dict[str, Any]]:
    return [t for t in TOOLS if APP_OF[t["name"]] == app]
