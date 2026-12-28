"""Google: Calendar (read events; add one after Confirm), Gmail (search and read; write a draft after Confirm, never
send) and Drive (find and read files). Each is its own connected app (cloud/connections.APPS) on the person's account."""

from __future__ import annotations

import asyncio
import base64
import re
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote

from kohda.attachments import files
from kohda.connectors.http import ToolError, call, fail, text

CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
DRIVE = "https://www.googleapis.com/drive/v3/files"
MAX_FILE = 10 * 1024 * 1024
EXPORT = {  # Google's own formats, as text Kohda can read
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}
EMAIL = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")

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
        "Nothing happens yet: they see your summary on a Confirm card. To reply in a thread, give its thread id.",
        "input_schema": {"type": "object", "properties": {
            "to": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 20},
            "cc": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            "subject": {"type": "string"}, "body": {"type": "string", "description": "Plain text"},
            "thread_id": {"type": "string"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card"}},
            "required": ["to", "subject", "body", "summary"]},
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
    return None


async def gmail_draft(caller: Any, args: dict) -> tuple[bool, str]:
    msg = EmailMessage()
    msg["To"] = ", ".join(map(str, args["to"]))
    if args.get("cc"):
        msg["Cc"] = ", ".join(map(str, args["cc"]))
    msg["Subject"] = str(args["subject"])[:300]
    msg.set_content(str(args["body"])[:50_000])
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    body = {"message": {"raw": raw, **({"threadId": str(args["thread_id"])} if args.get("thread_id") else {})}}
    try:
        res = await call(caller, "gmail", "POST", f"{GMAIL}/drafts", account=args.get("account"), json=body)
    except ToolError as e:
        return False, str(e)
    if res.status_code not in (200, 201):
        return False, str(fail(res, "Saving the draft"))
    who = f"?authuser={quote(str(args['account']))}" if args.get("account") else "u/0/"  # that account's Gmail
    return True, text({"draft": res.json().get("id"), "to": msg["To"], "subject": msg["Subject"],
                       "open": f"https://mail.google.com/mail/{who}#drafts"})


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


READS = {"calendar_events": calendar_events, "gmail_search": gmail_search, "gmail_read": gmail_read,
         "drive_search": drive_search, "drive_read": drive_read}
CHANGES = {"calendar_add_event": ("Add a calendar event", calendar_add_event, _check_event),
           "gmail_draft": ("Write an email draft", gmail_draft, _check_draft)}
APP_OF = {"calendar_events": "google_calendar", "calendar_add_event": "google_calendar", "gmail_search": "gmail",
          "gmail_read": "gmail", "gmail_draft": "gmail", "drive_search": "google_drive", "drive_read": "google_drive"}


def tools_for(app: str) -> list[dict[str, Any]]:
    return [t for t in TOOLS if APP_OF[t["name"]] == app]
