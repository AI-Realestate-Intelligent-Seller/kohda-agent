"""Turning a saved conversation into what the chat shows: bubbles, steps, sources, buttons, images, files (audio Kohda
made, files from the sandbox) and Confirm cards."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from kohda.agent_folder.skills import Folder, agent, load_all, visible
from kohda.attachments import images
from kohda.chat.context import attached_to
from kohda.connectors import CHANGES as APP_CHANGES
from kohda.connectors import sequences
from kohda.core.trace import traced
from kohda.graph.sandbox import ran_sandbox
from kohda.graph.tools import clean_buttons, clean_questions
from kohda.graph.web import fetches_in, searches_in


def skill_title(name: str) -> str:
    found = load_all()[1].get(name)
    return found.title if found else name


def _humanize(key: str) -> str:
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key).replace("_", " ").strip()
    return words[:1].upper() + words[1:].lower()


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
FILE_ID = re.compile(r"up:[\w-]{8,}")  # an attached file: the summary names it


MAX_SHOWN = 15_000  # of one field: all of an email (connectors/google.MAX_EMAIL), so nobody confirms words they didn't see


def fields_of(body: Any) -> list[list[str]]:
    """The Confirm card's details: each field of the body in plain words. Nested objects become "Options › Style"
    lines; generated ids are left out (they mean nothing to the person)."""
    out: list[list[str]] = []

    def add(label: str, value: Any) -> None:
        if value is None or value == "" or value == [] or value == {}:
            return
        if isinstance(value, str) and (UUID.match(value) or FILE_ID.fullmatch(value)):
            return
        if isinstance(value, list) and all(isinstance(v, str) and FILE_ID.fullmatch(v) for v in value):
            value = f"{len(value)} file{'s' if len(value) > 1 else ''}"
        if isinstance(value, dict):
            for k, v in value.items():
                add(f"{label} › {_humanize(k)}" if label else _humanize(k), v)
            return
        if isinstance(value, bool):
            shown = "Yes" if value else "No"
        elif isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
            shown = ", ".join(str(v) for v in value)
        elif isinstance(value, list):
            shown = "\n".join(f"{i}. " + "; ".join(f"{_humanize(k)}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                                                   for k, v in item.items() if v not in (None, "", [], {}))
                              if isinstance(item, dict) else f"{i}. {item}" for i, item in enumerate(value, 1))
        else:
            shown = str(value)
        out.append([label, shown if len(shown) <= MAX_SHOWN else shown[:MAX_SHOWN] + "…"])

    if isinstance(body, dict):
        if body.keys() == {"tool", "args"} and isinstance(body["args"], dict):
            # A connected app's change (connectors.ACTION): only its details, and whose account it is first (the
            # database gives the fields back in its own order).
            body = (sequences.card(body["args"]) if body["tool"] == "sequence_start"
                    else {"account": body["args"].get("account"), **body["args"]})
        add("", body)
    return out[:30]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    # Words cited from the web are split into neighbouring blocks mid-sentence: those join as they are. Text on either
    # side of a search (or thinking) is a new paragraph.
    parts = [""]
    for b in content:
        if isinstance(b, dict) and b.get("type") == "text":
            parts[-1] += b.get("text") or ""
        else:
            parts.append("")
    return "\n\n".join(p.strip() for p in parts if p.strip())


SEARCHED = "Searched the web"
SEARCHING = "Searching the web…"
LOOKING = "Looking at your image…"
READING_FILE = "Reading your file…"
SEARCHING_KNOWLEDGE = "Searching Hub knowledge…"
SEARCHED_KNOWLEDGE = "Searched Hub knowledge"
CITED = re.compile(r"\[S(\d{1,2})\]")
READ = "Read a web page"
READING = "Reading a web page…"
RAN_CODE = "Ran code in the sandbox"
MAX_SOURCES = 8


def _sources(content: Any) -> list[dict]:
    """The web pages the words cite."""
    return [{"title": " ".join(str(c.get("title") or c["url"]).split())[:120], "url": c["url"]}
            for b in (content if isinstance(content, list) else []) if isinstance(b, dict) and b.get("type") == "text"
            for c in b.get("citations") or [] if isinstance(c, dict) and re.match(r"https?://", str(c.get("url") or ""))]


MAX_FOUND = 5


def _found(content: Any) -> list[list[dict]]:
    """Pages read (web fetch) and each search's results, in rank order. Used when the answer has no citations: with
    filtered search, the code reads the results and Claude only sees what it kept, so it can't cite them."""
    lists: list[list[dict]] = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict) or not isinstance(b.get("content"), (list, dict)):
            continue
        if b.get("type") == "web_fetch_tool_result" and b["content"].get("type") == "web_fetch_result":
            lists.insert(0, [{"title": b["content"].get("title") or b["content"].get("url"), "url": b["content"].get("url")}])
        elif b.get("type") == "web_search_tool_result" and isinstance(b["content"], list):
            lists.append([{"title": r.get("title") or r.get("url"), "url": r.get("url")} for r in b["content"] if isinstance(r, dict)])
    return [[{"title": " ".join(str(x["title"]).split())[:120], "url": x["url"]} for x in found
             if re.match(r"https?://", str(x.get("url") or ""))] for found in lists]


def _top_found(lists: list[list[dict]]) -> list[dict]:
    """Pages read first, then each search's best results in turn; one per site."""
    out: list[dict] = []
    sites: set[str] = set()
    for rank in range(max((len(x) for x in lists), default=0)):
        for found in lists:
            if rank < len(found) and len(out) < MAX_FOUND:
                site = found[rank]["url"].split("/")[2].removeprefix("www.")
                if site not in sites:
                    sites.add(site)
                    out.append(found[rank])
    return out


# The person's connected apps (standalone Kohda): (while it runs, when done).
APP_READS = {
    "calendar_events": ("Checking your calendar…", "Checked your calendar"),
    "gmail_search": ("Searching your email…", "Searched your email"),
    "gmail_read": ("Reading an email…", "Read an email"),
    "sequence_list": ("Checking your follow-up emails…", "Checked your follow-up emails"),
    "drive_search": ("Searching your Drive…", "Searched your Drive"),
    "drive_read": ("Reading a Drive file…", "Read a Drive file"),
    "outlook_search": ("Searching your Outlook email…", "Searched your Outlook email"),
    "outlook_read": ("Reading an email…", "Read an email"),
    "outlook_events": ("Checking your Outlook calendar…", "Checked your Outlook calendar"),
    "onedrive_search": ("Searching your OneDrive…", "Searched your OneDrive"),
    "onedrive_list": ("Looking in your OneDrive…", "Looked in your OneDrive"),
    "onedrive_read": ("Reading a OneDrive file…", "Read a OneDrive file"),
    "github_get": ("Checking GitHub…", "Checked GitHub"),
    "fub_get": ("Checking Follow Up Boss…", "Checked Follow Up Boss"),
    "lofty_get": ("Checking Lofty…", "Checked Lofty"),
    "lob_proof": ("Making a proof with Lob…", "Made a proof with Lob"),
    "lob_get": ("Checking Lob…", "Checked Lob"),
    "dotloop_get": ("Checking dotloop…", "Checked dotloop"),
    "slack_search": ("Searching your Slack…", "Searched your Slack"),
    "slack_get": ("Checking Slack…", "Checked Slack"),
    "confirm_owner": ("Checking that it's you…", "Checked that it's you"),
}


IMAGES_PATH = "/assistant/images"


def _app_post(call: dict, path: str) -> bool:
    """A POST to this path of the app: through Kohda (api_action), or by the app's own page (app_call, whose path may
    have the API's prefix)."""
    args = call.get("args") or {}
    given = str(args.get("path", ""))
    return str(args.get("method", "")).upper() == "POST" and (
        (call.get("name") == "api_action" and given == path) or (call.get("name") == "app_call" and given.endswith(path)))


def _made_image(call: dict, result: Any) -> dict | None:
    """An image made in this tool call (the app's POST /assistant/images, or standalone Kohda's make_image), done, as
    the chat shows it."""
    args = call.get("args") or {}
    if call.get("name") == "make_image":
        text = result if isinstance(result, str) else ""
        start = text.find("{")
        try:
            got = json.loads(text[start:]) if start >= 0 else None
        except ValueError:
            return None
        if isinstance(got, dict) and got.get("image") and got.get("id"):
            return {"id": str(got["id"]), "name": str(got.get("name") or "image"), "mimeType": str(got.get("mimeType") or "image/png")}
        return None
    if not _app_post(call, IMAGES_PATH):
        return None
    text = result if isinstance(result, str) else ""
    start = text.find("{")
    try:
        return images.made(json.loads(text[start:])) if start >= 0 else None
    except ValueError:
        return None


AUDIO_PATH = "/assistant/audio"


def _made_audio(call: dict, result: Any) -> dict | None:
    """An MP3 the app made in this tool call (POST /assistant/audio, done), as the chat shows it (a player + Download)."""
    if not _app_post(call, AUDIO_PATH):
        return None
    text = result if isinstance(result, str) else ""
    start = text.find("{")
    try:
        made = json.loads(text[start:]) if start >= 0 else None
    except ValueError:
        return None
    if isinstance(made, dict) and made.get("audio") and str(made.get("id", "")).startswith("up:"):
        return {"id": made["id"], "name": str(made.get("name") or "audio.mp3"), "mimeType": str(made.get("mimeType") or "audio/mpeg")}
    return None


def _shows_inline(mime: str) -> bool:
    return mime.startswith("image/") and "svg" not in mime


def _add_file(reply: dict, f: dict) -> None:
    """A made file under the reply: pictures with the images, anything else (audio, CSV, PDF…) as a file to play or save."""
    key = "images" if _shows_inline(f["mimeType"]) else "files"
    if f["id"] not in {x["id"] for x in reply.get("images", []) + reply.get("files", [])}:
        reply.setdefault(key, []).append(f)


def _coding_watch(call: dict, result: Any) -> dict | None:
    """A plan or build this call started on the Coding desk: the chat follows it live (its progress, then the plan or the
    preview), so the person doesn't have to ask again."""
    args = call.get("args") or {}
    if call.get("name") != "api_action" or str(args.get("method", "")).upper() != "POST":
        return None
    path = re.split(r"[?#]", str(args.get("path", "")))[0]
    if path not in ("/coding/plans", "/coding/tasks"):
        return None
    text = result if isinstance(result, str) else ""
    start = text.find("{")
    try:
        made = json.loads(text[start:]) if start >= 0 else None
    except ValueError:
        return None
    if not isinstance(made, dict):
        return None
    if path == "/coding/plans" and made.get("sessionId") and made.get("file"):
        body = args.get("body") or {}
        title = str(body.get("title", ""))[:120]
        watch = {"kind": "plan", "session": str(made["sessionId"]), "file": str(made["file"]), "title": title}
        if isinstance(body.get("repo"), str) and body["repo"] not in ("", "hub"):
            watch["repo"] = body["repo"][:201]  # an admin's own GitHub repo (shown on the plan; Build it keeps it)
        return watch
    if path == "/coding/tasks" and made.get("id"):
        return {"kind": "task", "id": str(made["id"]), "number": made.get("number"), "title": str(made.get("title", ""))[:120]}
    return None


def _desk_task(call: dict, result: Any) -> int | None:
    """The number of the project's coding task this call started, moved on or read: the chat shows its live card."""
    if call["name"] == "coding_start":
        made = re.search(r"Task #(\d+) started", result if isinstance(result, str) else "")
        return int(made.group(1)) if made else None
    if call["name"] in ("coding_decide", "coding_status") and result is not None:
        number = (call.get("args") or {}).get("number")
        return number if isinstance(number, int) and number > 0 else None
    return None


def _iso_from_id(message_id: str | None) -> str | None:
    m = re.match(r"^q(\d{13})-", message_id or "")
    return datetime.fromtimestamp(int(m.group(1)) / 1000).astimezone().isoformat() if m else None


@traced(what="turn the saved history into chat bubbles: words, steps, buttons, Confirm cards", actions="the chat's proposed and finished changes", live="True while streaming (steps so far)", folder="the skills of the app around this chat, if it sent its own")
def present(messages: list[Any], actions: list[dict], is_staff: bool, *, live: bool = False, folder: Folder | None = None) -> list[dict]:
    by_call = {a["tool_call_id"]: a for a in actions}
    outcomes = {m.tool_call_id: m.status for m in messages if isinstance(m, ToolMessage)}
    answered = {m.tool_call_id: m.content for m in messages if isinstance(m, ToolMessage) and m.status != "error"}
    artifacts = {m.tool_call_id: m.artifact for m in messages if isinstance(m, ToolMessage) and isinstance(m.artifact, dict)}
    items: list[dict] = []
    at: str | None = None
    numbered: dict[int, dict] = {}  # this question's knowledge sources by [S…] number
    for m in messages:
        if isinstance(m, HumanMessage):
            numbered = {int(src["n"]): src for src in m.additional_kwargs.get("ragSources", [])}
            at = _iso_from_id(m.id) or at
            blocks = m.content if isinstance(m.content, list) else [{"type": "text", "text": m.content}]
            texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            item = {"role": "user", "text": texts[-1] if texts else "", "at": at, "id": m.id}
            if m.additional_kwargs.get("attachments"):
                # standalone Kohda can open every attached file; the Hub's app opens only pictures
                files = m.additional_kwargs["attachments"] if agent().app_api else attached_to(m)
                item["files"] = [{k: f[k] for k in ("name", "mimeType", "id") if k in f} for f in files]
            items.append(item)
            continue
        if not isinstance(m, AIMessage):
            continue
        reply = items[-1] if items and items[-1]["role"] == "assistant" else None
        if reply is None:
            reply = {"role": "assistant", "text": "", "steps": [SEARCHED_KNOWLEDGE] if numbered else [], "at": at,
                     **({"id": items[-1]["id"]} if items else {})}  # an answer goes by its question's id
            items.append(reply)
        said = _text(m.content).strip()
        if said:
            reply["text"] = f"{reply['text']}\n\n{said}" if reply["text"] else said
        if searches_in(m) and SEARCHED not in reply["steps"]:
            reply["steps"].append(SEARCHED)
        if fetches_in(m) and READ not in reply["steps"]:
            reply["steps"].append(READ)
        for call in m.tool_calls:
            for src in (artifacts.get(call["id"]) or {}).get("sources", []):
                numbered[int(src["n"])] = src
        for n in CITED.findall(said):
            src = numbered.get(int(n))
            refs = reply.setdefault("references", [])
            if src and int(n) not in {x["n"] for x in refs}:
                # Only documents that were really found, and only Hub pages that exist for them (never invented).
                refs.append({"n": int(n), "title": src["title"], **({"url": src["url"]} if src.get("url") else {})})
        for source in _sources(m.content):
            cited = reply.setdefault("sources", [])
            if len(cited) < MAX_SOURCES and source["url"] not in {c["url"] for c in cited}:
                cited.append(source)
        reply.setdefault("_found", []).extend(_found(m.content))
        if ran_sandbox(m) and RAN_CODE not in reply["steps"]:
            reply["steps"].append(RAN_CODE)
        for handed in m.additional_kwargs.get("sandboxFiles", []):
            if handed.get("upload"):
                up = handed["upload"]
                _add_file(reply, {"id": up["id"], "name": str(up.get("name") or "file"), "mimeType": str(up.get("mimeType") or "application/octet-stream")})
            else:
                note = f"Couldn't hand over {handed.get('name') or 'a file'} ({handed.get('failed') or 'failed'})"
                if note not in reply["steps"]:
                    reply["steps"].append(note)
        for call in m.tool_calls:
            watch = _coding_watch(call, answered.get(call["id"]))
            if watch:
                reply.setdefault("coding", []).append(watch)
            task = _desk_task(call, answered.get(call["id"]))
            if task and task not in reply.get("codingTasks", []):
                reply.setdefault("codingTasks", []).append(task)
            picture = _made_image(call, answered.get(call["id"]))
            if picture and picture["id"] not in {p["id"] for p in reply.setdefault("images", [])}:
                reply["images"].append(picture)
            sound = _made_audio(call, answered.get(call["id"]))
            if sound:
                _add_file(reply, sound)
            label = None
            if call["name"] == "api_read":
                found = next((s for s in visible(is_staff) if s.allows("GET", re.split(r"[?#]", str(call["args"].get("path", "")))[0])), None)
                label = f"Checked {found.title}" if found else "Looked something up"
                if live:
                    outcome = outcomes.get(call["id"])
                    if outcome is None:
                        label = f"Checking {found.title}…" if found else "Looking up information…"
                    elif outcome == "error":
                        label = f"Couldn't check {found.title}" if found else "Lookup failed"
            elif call["name"] == "app_call":  # an app's own page made it (its chat panel)
                method, path = str((call["args"] or {}).get("method", "")).upper(), str((call["args"] or {}).get("path", ""))
                a, outcome = by_call.get(call["id"]), outcomes.get(call["id"])
                if method == "GET":
                    title = folder.title_for(method, path.removeprefix(folder.agent.api_prefix), True) if folder else None
                    if outcome == "error" and not live:
                        label = None  # refused or failed: the words say what matters
                    elif outcome is None:
                        label = f"Checking {title}…" if title else "Looking up information…"
                    else:
                        label = (f"Couldn't check {title}" if title else "Lookup failed") if outcome == "error" else f"Checked {title}" if title else "Looked something up"
                    if not live and outcome is None:
                        label = None
                elif a and a["status"] not in ("pending", "running"):
                    label = (f"✓ {a['summary']}" if a["status"] == "done" else f"✗ {a['summary']} (failed)" if a["status"] == "failed"
                             else f"Not done: {a['summary']}")
            elif call["name"] == "search_knowledge":
                outcome = outcomes.get(call["id"])
                label = SEARCHING_KNOWLEDGE if live and outcome is None else SEARCHED_KNOWLEDGE
            elif call["name"] == "get_document":
                label = "Read a Hub document"
            elif call["name"] == "search_memories":
                label = "Checked my notes"
            elif call["name"] in ("code_search", "code_list"):
                outcome = outcomes.get(call["id"])
                label = "Searching the code…" if live and outcome is None else "Searched the code"
            elif call["name"] in ("project_search", "project_list"):
                outcome = outcomes.get(call["id"])
                label = "Searching the project…" if live and outcome is None else "Searched the project"
            elif call["name"] == "project_read":
                path = str((call["args"] or {}).get("path", "")).rsplit("/", 1)[-1]
                label = f"Read {path}" if path else "Read the project's code"
            elif call["name"] == "coding_status":
                n = (call["args"] or {}).get("number")
                label = f"Checked coding task #{n}" if n else "Checked the coding tasks"
            elif call["name"] in ("db_tables", "db_query", "db_preview"):
                outcome = outcomes.get(call["id"])
                label = "Looking in the database…" if live and outcome is None else "Looked in the database"
            elif call["name"] == "code_read":
                path = str((call["args"] or {}).get("path", "")).rsplit("/", 1)[-1]
                label = f"Read {path}" if path else "Read the code"
            elif call["name"] == "use_agent":
                used = (artifacts.get(call["id"]) or {}).get("agent")
                label = f"Used {used['name']}" if used else None
            elif call["name"] == "read_agent":
                label = "Looked at the agent"
            elif call["name"] in ("remember", "forget"):
                label = "Saved to memory" if call["name"] == "remember" else "Removed from memory"
            elif call["name"] in APP_READS:
                outcome = outcomes.get(call["id"])
                doing, done = APP_READS[call["name"]]
                label = doing if live and outcome is None else f"Couldn't: {done.lower()}" if outcome == "error" else done
            elif call["name"] == "connect_account":
                button = (artifacts.get(call["id"]) or {}).get("connect")
                if button and button["value"] not in {b["value"] for b in reply.get("buttons", [])}:
                    reply.setdefault("buttons", []).append(button)
            elif call["name"] == "show_buttons":
                shown = clean_buttons(call["args"] or {})
                if isinstance(shown, list) and outcomes.get(call["id"]) != "error":  # refused: not drawn
                    if folder and folder.url:  # the app's own pages, not Kohda's
                        shown = [{**b, "value": folder.url + b["value"]} if b["kind"] == "open" and b["value"].startswith("/") else b for b in shown]
                    kept = [b for b in reply.get("buttons", []) if b["value"] not in {x["value"] for x in shown}]
                    reply["buttons"] = [*kept, *shown]  # a Connect button from connect_account stays
            elif call["name"] == "ask_questions":
                asked = clean_questions(call["args"] or {})
                if isinstance(asked, dict) and outcomes.get(call["id"]) != "error":
                    reply["ask"] = asked
            elif call["name"] in ("api_action", "make_image", "db_change", "save_agent", "delete_agent", *APP_CHANGES):
                a = by_call.get(call["id"])
                if not a and agent().is_instant(str(call["args"].get("method", "")).upper(), str(call["args"].get("path", ""))):
                    what = " ".join(str(call["args"].get("summary", "")).split())
                    outcome = outcomes.get(call["id"])
                    if live and outcome is None:
                        label = f"Running: {what}" if what else "Running the action…"
                    else:
                        label = f"✗ {what} (failed)" if outcome == "error" else f"✓ {what}"
                elif not a or a["status"] in ("pending", "running"):
                    continue  # the Confirm card shows it
                else:
                    label = (f"✓ {a['summary']}" if a["status"] == "done"
                             else f"✗ {a['summary']} (failed)" if a["status"] == "failed"
                             else f"Not done: {a['summary']}")
            if label and label not in reply["steps"]:
                reply["steps"].append(label)
    for item in items:  # no citations: show the pages it read and searched instead, labeled as such
        found = item.pop("_found", None)
        if found and not item.get("sources"):
            item["sources"], item["sourcesSearched"] = _top_found(found), True
    return items
