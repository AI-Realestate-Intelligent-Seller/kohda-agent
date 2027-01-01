"""Google: Calendar (read events; add, change or delete one after Confirm), Gmail (search and read; write a draft or send
after Confirm) and Drive (find and read files; create or change one after Confirm). Each is its own connected app (cloud/connections.APPS) on the person's account."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote

from kohda.attachments import files
from kohda.connectors.http import ToolError, call, fail, text

FILE = re.compile(r"^[A-Za-z0-9_-]{10,100}$")
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
DRIVE = "https://www.googleapis.com/drive/v3/files"
MAX_FILE = 10 * 1024 * 1024
EXPORT = {  # Google's own formats, as text Kohda can read
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}
MAIL_ID = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
MAX_EMAIL = 15_000
EMAIL = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")

KINDS = {  # drive_create: the file Google makes, and how its content is sent
    "document": ("application/vnd.google-apps.document", "text/markdown"),
    "spreadsheet": ("application/vnd.google-apps.spreadsheet", "text/csv"),
    "text": ("text/plain", "text/plain"),
}
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
MAX_TEXT_OUT = 100_000  # characters written to a file at once
EVENT_CHANGE = {  # Outlook's calendar takes the same
    "id": {"type": "string"}, "event": {"type": "string", "description": "The event's title now, exactly"},
    "new_title": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
    "location": {"type": "string"}, "description": {"type": "string"},
    "summary": {"type": "string", "description": "One plain sentence for the Confirm card, with the event and its day"},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "calendar_events",
        "description": "The person's Google Calendar events (primary calendar) between two times, optionally matching "
        "words. Times are ISO 8601 with their offset (e.g. 2026-12-24T00:00:00+05:00); default: the next 7 days.",
        "input_schema": {"type": "object", "properties": {
            "start": {"type": "string"}, "end": {"type": "string"},
            "query": {"type": "string", "description": "Words to match in the event"},
            "max": {"type": "integer", "minimum": 1, "maximum": 50}}},
    },
    {
        "name": "calendar_add_event",
        "description": "Add an event to the person's Google Calendar. Nothing happens yet: they see your summary on a "
        "Confirm card. Times are ISO 8601 with their offset; for an all-day event give dates (YYYY-MM-DD) instead. "
        "Guests get Google's invitation email only if you list them.",
        "input_schema": {"type": "object", "properties": {
            "title": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
            "location": {"type": "string"}, "description": {"type": "string"},
            "guests": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["title", "start", "end", "summary"]},
    },
    {
        "name": "gmail_search",
        "description": "Search the person's Gmail with Gmail's own search words (from:, to:, subject:, is:unread, "
        "newer_than:7d, has:attachment…). Gives sender, subject, date and a snippet of each; read one with gmail_read.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}, "max": {"type": "integer", "minimum": 1, "maximum": 25}}, "required": ["query"]},
    },
    {
        "name": "gmail_read",
        "description": "Read one email (its id from gmail_search): headers and the text of the message.",
        "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    },
    {
        "name": "gmail_draft",
        "description": "Write an email as a draft in the person's Gmail (it is NOT sent: they send it from Gmail). "
        "Nothing happens yet: they see your summary on a Confirm card. To reply, give reply_to (and the thread's own subject).",
        "input_schema": {"type": "object", "properties": {
            "to": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20},
            "cc": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "subject": {"type": "string"}, "body": {"type": "string", "description": "Plain text"},
            "reply_to": {"type": "string", "description": "The id of the email answered (from gmail_search)"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["to", "subject", "body", "summary"]},
    },
    {
        "name": "gmail_send",
        "description": "Send an email from the person's Gmail. Only when they clearly asked to send it (otherwise write a "
        "draft). Nothing happens yet: they see who it goes to and all its words on a Confirm card. To reply, give reply_to "
        "(and the thread's own subject). To send a draft you wrote, send the same email, then say the draft is still there.",
        "input_schema": {"type": "object", "properties": {
            "to": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20},
            "cc": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "subject": {"type": "string"}, "body": {"type": "string", "description": "Plain text"},
            "reply_to": {"type": "string", "description": "The id of the email answered (from gmail_search)"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["to", "subject", "body", "summary"]},
    },
    {
        "name": "calendar_change_event",
        "description": "Change one event in the person's Google Calendar (its id from calendar_events). Nothing happens yet: "
        "they see a Confirm card. Give only what changes; start and end go together. Guests are told by Google. Of a "
        "repeating event, only that one changes.",
        "input_schema": {"type": "object", "properties": EVENT_CHANGE, "required": ["id", "event", "summary"]},
    },
    {
        "name": "calendar_delete_event",
        "description": "Delete one event from the person's Google Calendar (its id from calendar_events). Nothing happens "
        "yet: they see a Confirm card. Guests are told by Google. Of a repeating event, only that one goes.",
        "input_schema": {"type": "object", "properties": {k: EVENT_CHANGE[k] for k in ("id", "event", "summary")},
                         "required": ["id", "event", "summary"]},
    },
    {
        "name": "drive_search",
        "description": "Find files in the person's Google Drive by words in their name or text. Gives id, name, type, "
        "last change and link; read one with drive_read.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}, "max": {"type": "integer", "minimum": 1, "maximum": 30}}, "required": ["query"]},
    },
    {
        "name": "drive_read",
        "description": "Read a Drive file's text (its id from drive_search): Google Docs, Sheets (as CSV), Slides, PDF, "
        "Word, Excel, CSV and text files.",
        "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    },
    {
        "name": "drive_create",
        "description": "Create a file in the person's Google Drive. Nothing happens yet: they see it on a Confirm card. kind: "
        "document (a Google Doc; content may use Markdown), spreadsheet (a Google Sheet; content is CSV) or text.",
        "input_schema": {"type": "object", "properties": {
            "name": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}, "content": {"type": "string"},
            "folder_id": {"type": "string", "description": "A folder's id from drive_search; left out: My Drive"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["name", "kind", "content", "summary"]},
    },
    {
        "name": "drive_change",
        "description": "Change a file in the person's Google Drive: rename it, or replace ALL of its content (Google Docs, "
        "Google Sheets as CSV, and text files; read it first and keep what should stay). Replacing a Doc or Sheet loses "
        "formatting, comments and other tabs: say so before they confirm. Nothing happens yet: they see a Confirm card.",
        "input_schema": {"type": "object", "properties": {
            "id": {"type": "string"}, "file": {"type": "string", "description": "The file's name now, exactly"},
            "new_name": {"type": "string"}, "content": {"type": "string", "description": "The whole new content"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["id", "file", "summary"]},
    },
]


def _when(value: str) -> dict[str, str]:
    v = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return {"date": v}
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as e:
        raise ToolError(f"'{value}' isn't a date or time Kohda can read. Use ISO 8601, e.g. 2026-12-24T15:00:00+05:00.") from e
    return {"dateTime": v}


def _iso(value: str | None, default: datetime) -> str:
    if not value:
        return default.isoformat()
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).isoformat()
    except ValueError as e:
        raise ToolError(f"'{value}' isn't a time Kohda can read. Use ISO 8601 with the offset.") from e


async def calendar_events(caller: Any, args: dict) -> str:
    begin = datetime.now(UTC)
    params = {"timeMin": _iso(args.get("start"), begin), "timeMax": _iso(args.get("end"), begin + timedelta(days=7)),
              "singleEvents": "true", "orderBy": "startTime", "maxResults": str(min(int(args.get("max") or 25), 50))}
    if args.get("query"):
        params["q"] = str(args["query"])[:200]
    res = await call(caller, "google_calendar", "GET", CAL, account=args.get("account"), params=params)
    if res.status_code != 200:
        raise fail(res, "Reading the calendar")
    events = [{"id": e.get("id"), "title": e.get("summary") or "(no title)", "start": (e.get("start") or {}),
               "end": (e.get("end") or {}), "location": e.get("location"),
               "guests": [a.get("email") for a in e.get("attendees", [])][:20] or None, "link": e.get("htmlLink")}
              for e in res.json().get("items", [])]
    return text({"timeZone": res.json().get("timeZone"), "events": events} if events else "No events in that time.")


def _check_event(args: dict) -> str | None:
    if not str(args.get("title") or "").strip():
        return "Give the event a title."
    try:
        _when(str(args.get("start") or "")), _when(str(args.get("end") or ""))
    except ToolError as e:
        return str(e)
    bad = [g for g in args.get("guests") or [] if not EMAIL.match(str(g))]
    return f"Not email addresses: {', '.join(map(str, bad))}." if bad else None


async def calendar_add_event(caller: Any, args: dict) -> tuple[bool, str]:
    guests = [str(g) for g in args.get("guests") or []]
    body = {"summary": str(args["title"])[:300], "start": _when(str(args["start"])), "end": _when(str(args["end"])),
            **({"location": str(args["location"])[:500]} if args.get("location") else {}),
            **({"description": str(args["description"])[:8000]} if args.get("description") else {}),
            **({"attendees": [{"email": g} for g in guests]} if guests else {})}
    try:
        res = await call(caller, "google_calendar", "POST", CAL, account=args.get("account"), json=body, params={"sendUpdates": "all" if guests else "none"})
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201):
        return False, str(fail(res, "Adding the event"))
    made = res.json()
    return True, text({"added": made.get("summary"), "start": made.get("start"), "link": made.get("htmlLink")})


def same(now: Any, said: Any) -> bool:
    """The name on the Confirm card is the thing's real name."""
    return " ".join(str(now or "").split()).lower() == " ".join(str(said or "").split()).lower()


def check_event_id(args: dict) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9_=+/-]{3,512}", str(args.get("id") or "")):
        return "Give the event's id (look the event up first)."
    return None if str(args.get("event") or "").strip() else "Give the event's title now."


def _check_event_change(args: dict) -> str | None:
    if problem := check_event_id(args):
        return problem
    if not any(args.get(k) for k in ("new_title", "start", "end", "location", "description")):
        return "Say what changes."
    if bool(args.get("start")) != bool(args.get("end")):
        return "Give both start and end."
    return _check_event({**args, "title": "x"}) if args.get("start") else None


async def _event_named(caller: Any, args: dict) -> str | None:
    """Why this event must not be touched: it isn't the one the card named."""
    res = await call(caller, "google_calendar", "GET", f"{CAL}/{quote(args['id'], safe='')}", account=args.get("account"))
    if res.status_code != 200:
        return str(fail(res, "Opening the event"))
    title = res.json().get("summary") or "(no title)"
    return None if same(title, args["event"]) else f"Nothing was changed: that event is '{title}', not '{args['event']}'. Look it up again."


async def calendar_change_event(caller: Any, args: dict) -> tuple[bool, str]:
    body = {**({"summary": str(args["new_title"])[:300]} if args.get("new_title") else {}),
            **({"start": _patch_when(args["start"]), "end": _patch_when(args["end"])} if args.get("start") else {}),
            **({"location": str(args["location"])[:500]} if args.get("location") else {}),
            **({"description": str(args["description"])[:8000]} if args.get("description") else {})}
    try:
        if problem := await _event_named(caller, args):
            return False, problem
        res = await call(caller, "google_calendar", "PATCH", f"{CAL}/{quote(args['id'], safe='')}", account=args.get("account"),
                         json=body, params={"sendUpdates": "all"})
    except ToolError as e:
        return False, str(e)
    if res.status_code != 200:
        return False, str(fail(res, "Changing the event"))
    return True, text({"changed": res.json().get("summary"), "start": res.json().get("start"), "link": res.json().get("htmlLink")})


def _patch_when(value: Any) -> dict[str, str | None]:
    """A change from a timed to an all-day event, or back, must also clear the other one."""
    return {"date": None, "dateTime": None, **_when(str(value))}


async def calendar_delete_event(caller: Any, args: dict) -> tuple[bool, str]:
    try:
        if problem := await _event_named(caller, args):
            return False, problem
        res = await call(caller, "google_calendar", "DELETE", f"{CAL}/{quote(args['id'], safe='')}", account=args.get("account"),
                         params={"sendUpdates": "all"})
    except ToolError as e:
        return False, str(e)
    return (True, text({"deleted": args["event"]})) if res.status_code in (200, 204) else (False, str(fail(res, "Deleting the event")))


async def gmail_search(caller: Any, args: dict) -> str:
    res = await call(caller, "gmail", "GET", f"{GMAIL}/messages", account=args.get("account"),
                     params={"q": str(args.get("query") or "")[:500], "maxResults": str(min(int(args.get("max") or 10), 25))})
    if res.status_code != 200:
        raise fail(res, "Searching Gmail")
    ids = [m["id"] for m in res.json().get("messages", [])]
    if not ids:
        return "No emails match."

    async def meta(mid: str) -> dict:
        got = await call(caller, "gmail", "GET", f"{GMAIL}/messages/{mid}", account=args.get("account"),
                         params=[("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "To"),
                                 ("metadataHeaders", "Subject"), ("metadataHeaders", "Date")])
        m = got.json() if got.status_code == 200 else {}
        heads = {h["name"].lower(): h["value"] for h in (m.get("payload") or {}).get("headers", [])}
        return {"id": mid, "thread_id": m.get("threadId"), "from": heads.get("from"), "to": heads.get("to"),
                "subject": heads.get("subject"), "date": heads.get("date"), "snippet": m.get("snippet"),
                "unread": "UNREAD" in (m.get("labelIds") or [])}

    return text(await asyncio.gather(*(meta(i) for i in ids)))


def _body(part: dict) -> str:
    """The plain text of a message (HTML with its tags taken out when there's no plain part)."""
    plain, html = [], []

    def walk(p: dict) -> None:
        data = (p.get("body") or {}).get("data")
        mime = p.get("mimeType", "")
        if data and mime == "text/plain":
            plain.append(base64.urlsafe_b64decode(data + "==").decode("utf-8", "replace"))
        elif data and mime == "text/html":
            html.append(base64.urlsafe_b64decode(data + "==").decode("utf-8", "replace"))
        for child in p.get("parts", []) or []:
            walk(child)

    walk(part)
    if plain:
        return "\n".join(plain)
    words = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", "\n".join(html), flags=re.I)
    return re.sub(r"\s+\n", "\n", re.sub(r"<[^>]+>", " ", words)).strip()


async def gmail_read(caller: Any, args: dict) -> str:
    mid = str(args.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", mid):
        raise ToolError("Give an email id from gmail_search.")
    res = await call(caller, "gmail", "GET", f"{GMAIL}/messages/{mid}", account=args.get("account"), params={"format": "full"})
    if res.status_code != 200:
        raise fail(res, "Reading the email")
    m = res.json()
    heads = {h["name"].lower(): h["value"] for h in (m.get("payload") or {}).get("headers", [])}
    return text({k: heads.get(k) for k in ("from", "to", "cc", "subject", "date")} | {
        "thread_id": m.get("threadId"), "text": _body(m.get("payload") or {})})


def _check_draft(args: dict) -> str | None:
    people = [*(args.get("to") or []), *(args.get("cc") or [])]
    if not args.get("to"):
        return "Say who the email is to."
    bad = [p for p in people if not EMAIL.match(str(p))]
    if bad:
        return f"Not email addresses: {', '.join(map(str, bad))}."
    if not str(args.get("subject") or "").strip() or not str(args.get("body") or "").strip():
        return "Give the email a subject and a body."
    if len(str(args["body"])) > MAX_EMAIL:  # the Confirm card shows all of it
        return f"Keep the email under {MAX_EMAIL} characters."
    if args.get("reply_to") and not MAIL_ID.match(str(args["reply_to"])):
        return "reply_to must be an email id from gmail_search."
    return None


async def _email(caller: Any, args: dict, headers: dict[str, str] | None = None) -> dict:
    """The email as Gmail takes it, with any extra headers. A reply carries the headers that keep it in its thread for everyone."""
    msg = EmailMessage()
    msg["To"] = ", ".join(map(str, args["to"]))
    if args.get("cc"):
        msg["Cc"] = ", ".join(map(str, args["cc"]))
    msg["Subject"] = str(args["subject"])[:300]
    thread = args.get("thread_id")
    if args.get("reply_to"):
        res = await call(caller, "gmail", "GET", f"{GMAIL}/messages/{args['reply_to']}", account=args.get("account"),
                         params=[("format", "metadata"), ("metadataHeaders", "Message-ID"), ("metadataHeaders", "References")])
        if res.status_code != 200:
            raise fail(res, "Opening the email to reply to")
        thread = res.json().get("threadId")
        heads = {h["name"].lower(): " ".join(h["value"].split()) for h in (res.json().get("payload") or {}).get("headers", [])}
        if heads.get("message-id"):
            msg["In-Reply-To"] = heads["message-id"]
            msg["References"] = f"{heads.get('references', '')} {heads['message-id']}".strip()
    for name, value in (headers or {}).items():
        msg[name] = value
    msg.set_content(str(args["body"]))
    whole = msg.as_bytes(policy=msg.policy.clone(max_line_length=998))  # a long link in a header stays readable
    return {"raw": base64.urlsafe_b64encode(whole).decode(), **({"threadId": str(thread)} if thread else {})}


async def gmail_draft(caller: Any, args: dict) -> tuple[bool, str]:
    try:
        res = await call(caller, "gmail", "POST", f"{GMAIL}/drafts", account=args.get("account"),
                         json={"message": await _email(caller, args)})
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201):
        return False, str(fail(res, "Saving the draft"))
    who = f"?authuser={quote(str(args['account']))}" if args.get("account") else "u/0/"  # that account's Gmail
    return True, text({"draft": res.json().get("id"), "to": ", ".join(map(str, args["to"])), "subject": args["subject"],
                       "open": f"https://mail.google.com/mail/{who}#drafts"})


async def gmail_send(caller: Any, args: dict) -> tuple[bool, str]:
    try:
        res = await call(caller, "gmail", "POST", f"{GMAIL}/messages/send", account=args.get("account"), json=await _email(caller, args))
    except ToolError as e:
        return False, str(e)
    if res.status_code != 200:
        return False, str(fail(res, "Sending the email"))
    return True, text({"sent": True, "to": ", ".join(map(str, args["to"])), "subject": args["subject"]})


async def drive_search(caller: Any, args: dict) -> str:
    words = str(args.get("query") or "").replace("\\", " ").replace("'", " ").strip()[:200]
    if not words:
        raise ToolError("Say what to look for.")
    q = f"(name contains '{words}' or fullText contains '{words}') and trashed = false"
    res = await call(caller, "google_drive", "GET", DRIVE, account=args.get("account"), params={
        "q": q, "pageSize": str(min(int(args.get("max") or 10), 30)), "orderBy": "modifiedTime desc",
        "fields": "files(id,name,mimeType,modifiedTime,webViewLink,size)",
        "includeItemsFromAllDrives": "true", "supportsAllDrives": "true"})
    if res.status_code != 200:
        raise fail(res, "Searching Drive")
    found = res.json().get("files", [])
    return text(found) if found else "No files match."


async def drive_read(caller: Any, args: dict) -> str:
    fid = str(args.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,100}", fid):
        raise ToolError("Give a file id from drive_search.")
    res = await call(caller, "google_drive", "GET", f"{DRIVE}/{fid}", account=args.get("account"), params={"fields": "id,name,mimeType,size", "supportsAllDrives": "true"})
    if res.status_code != 200:
        raise fail(res, "Opening the file")
    meta = res.json()
    mime, name = meta.get("mimeType", ""), meta.get("name", "file")
    if mime in EXPORT:
        got = await call(caller, "google_drive", "GET", f"{DRIVE}/{fid}/export", account=args.get("account"), params={"mimeType": EXPORT[mime]})
        if got.status_code != 200:
            raise fail(got, "Reading the file")
        return text(f"# {name}\n\n{got.text}")
    how = files.kind({"name": name, "mimeType": mime})
    if not how:
        return f"{name} is a {mime or 'file'} Kohda can't read as text."
    if int(meta.get("size") or 0) > MAX_FILE:
        return f"{name} is too big to read here (over 10 MB)."
    got = await call(caller, "google_drive", "GET", f"{DRIVE}/{fid}", account=args.get("account"), params={"alt": "media", "supportsAllDrives": "true"})
    if got.status_code != 200:
        raise fail(got, "Reading the file")
    words = await asyncio.to_thread(files.extract, how, got.content[:MAX_FILE])
    return text(f"# {name}\n\n{words}")


def _check_create(args: dict) -> str | None:
    if not str(args.get("name") or "").strip() or not str(args.get("content") or "").strip():
        return "Give the file a name and content."
    if args.get("kind") not in KINDS:
        return f"kind must be one of: {', '.join(KINDS)}."
    if args.get("folder_id") and not FILE.match(str(args["folder_id"])):
        return "folder_id must be a folder's id from drive_search."
    return f"Keep the content under {MAX_TEXT_OUT} characters." if len(str(args["content"])) > MAX_TEXT_OUT else None


async def drive_create(caller: Any, args: dict) -> tuple[bool, str]:
    made_as, sent_as = KINDS[args["kind"]]
    meta = {"name": str(args["name"])[:200], "mimeType": made_as, **({"parents": [args["folder_id"]]} if args.get("folder_id") else {})}
    edge = f"kohda{secrets.token_hex(12)}"
    body = (f"--{edge}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
            f"--{edge}\r\nContent-Type: {sent_as}; charset=UTF-8\r\n\r\n{args['content']}\r\n--{edge}--").encode()
    try:
        res = await call(caller, "google_drive", "POST", UPLOAD, account=args.get("account"), content=body,
                         params={"uploadType": "multipart", "fields": "id,name,webViewLink", "supportsAllDrives": "true"},
                         headers={"Content-Type": f"multipart/related; boundary={edge}"})
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201):
        return False, str(fail(res, "Creating the file"))
    return True, text({"created": res.json().get("name"), "id": res.json().get("id"), "link": res.json().get("webViewLink")})


def _check_change(args: dict) -> str | None:
    if not FILE.match(str(args.get("id") or "")) or not str(args.get("file") or "").strip():
        return "Give the file's id from drive_search, and its name now."
    if not str(args.get("new_name") or "").strip() and not str(args.get("content") or "").strip():
        return "Say what changes: new_name, content, or both."
    return f"Keep the content under {MAX_TEXT_OUT} characters." if len(str(args.get("content") or "")) > MAX_TEXT_OUT else None


async def drive_change(caller: Any, args: dict) -> tuple[bool, str]:
    account, url = args.get("account"), f"{DRIVE}/{args['id']}"
    try:
        res = await call(caller, "google_drive", "GET", url, account=account, params={"fields": "name,mimeType", "supportsAllDrives": "true"})
        if res.status_code != 200:
            return False, str(fail(res, "Opening the file"))
        name, mime = res.json().get("name", ""), res.json().get("mimeType", "")
        if not same(name, args["file"]):  # the card named another file
            return False, f"Nothing was changed: that file is called '{name}', not '{args['file']}'. Look it up again."
        if args.get("content"):
            sent_as = next((how for kind, how in KINDS.values() if kind == mime), mime if mime.startswith("text/") else None)
            if not sent_as:
                return False, f"Nothing was changed: Kohda can't write a {mime or 'file of this kind'}. Make a new file instead."
            res = await call(caller, "google_drive", "PATCH", f"{UPLOAD}/{args['id']}", account=account, content=str(args["content"]).encode(),
                             params={"uploadType": "media", "supportsAllDrives": "true"}, headers={"Content-Type": f"{sent_as}; charset=UTF-8"})
            if res.status_code != 200:
                return False, str(fail(res, "Changing the file"))
        if args.get("new_name"):
            res = await call(caller, "google_drive", "PATCH", url, account=account, json={"name": str(args["new_name"])[:200]},
                             params={"supportsAllDrives": "true"})
            if res.status_code != 200:
                return False, ("The content was changed, but not the name. " if args.get("content") else "") + str(fail(res, "Renaming the file"))
    except ToolError as e:
        return False, str(e)
    return True, text({"changed": args.get("new_name") or name, "link": f"https://drive.google.com/open?id={args['id']}",
                       "earlier version": "in the file's version history in Google Drive" if args.get("content") else None})


READS = {"calendar_events": calendar_events, "gmail_search": gmail_search, "gmail_read": gmail_read,
         "drive_search": drive_search, "drive_read": drive_read}
CHANGES = {"calendar_add_event": ("Add a calendar event", calendar_add_event, _check_event),
           "calendar_change_event": ("Change a calendar event (its guests are told)", calendar_change_event, _check_event_change),
           "calendar_delete_event": ("Delete a calendar event (its guests are told)", calendar_delete_event, check_event_id),
           "gmail_draft": ("Write an email draft", gmail_draft, _check_draft),
           "gmail_send": ("Send an email", gmail_send, _check_draft),
           "drive_create": ("Create a file in Google Drive", drive_create, _check_create),
           "drive_change": ("Change a file in Google Drive", drive_change, _check_change)}
APP_OF = {"calendar_events": "google_calendar", "calendar_add_event": "google_calendar",
          "calendar_change_event": "google_calendar", "calendar_delete_event": "google_calendar", "gmail_send": "gmail",
          "drive_create": "google_drive", "drive_change": "google_drive", "gmail_search": "gmail",
          "gmail_read": "gmail", "gmail_draft": "gmail", "drive_search": "google_drive", "drive_read": "google_drive"}


def tools_for(app: str) -> list[dict[str, Any]]:
    return [t for t in TOOLS if APP_OF[t["name"]] == app]
