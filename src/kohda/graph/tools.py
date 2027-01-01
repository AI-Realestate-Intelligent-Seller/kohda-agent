"""Kohda's own tools as the model sees them, and the checks on what it sends them (buttons, new ids)."""

from __future__ import annotations

import re
import uuid
from typing import Any

from langchain_core.messages import ToolMessage

from kohda.core.config import settings

BUTTON_KINDS = ("reply", "open", "copy", "text", "email", "ask")
ADDRESS = re.compile(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+")
# Tools that only show something under the reply: they end the turn (graph/builder.py).
SHOWS = ("show_buttons", "ask_questions")
MAX_QUESTIONS = 6


STOPPED = "Not run: the person tapped Stop."


def clean_buttons(args: dict) -> list[dict] | str:
    """show_buttons input → the buttons the app draws, or an error to send back to the model."""
    raw = args.get("buttons")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        return "buttons must be a list of 1 to 12 buttons."
    out = []
    for b in raw:
        if not isinstance(b, dict):
            return "Each button is an object."
        label = " ".join(str(b.get("label", "")).split())
        kinds = [k for k in BUTTON_KINDS if isinstance(b.get(k), str) and b[k].strip()]
        if not 1 <= len(label) <= 60 or len(kinds) != 1:
            return "Each button needs a label (1-60 characters) and exactly one of: " + ", ".join(BUTTON_KINDS) + "."
        kind, value = kinds[0], b[kinds[0]].strip()
        if len(value) > 2000:
            return f"The {kind} value of '{label}' is too long."
        if kind == "open" and not (value.startswith("/") and not value.startswith("//") or value.startswith("https://")):
            return "open takes a page path starting with / or an https:// link."
        button = {"label": label, "kind": kind, "value": value}
        if kind == "email":
            if ADDRESS.fullmatch(value):
                return "email is the email's words, not an address. Put the address in to."
            if isinstance(b.get("subject"), str):
                button["subject"] = b["subject"].strip()[:150]
            if to := str(b.get("to") or "").strip():
                if not ADDRESS.fullmatch(to):
                    return f"to is one email address, not '{to[:60]}'."
                button["to"] = to
        out.append(button)
    return out


def clean_questions(args: dict) -> dict | str:
    """ask_questions input → the form the chat draws, or an error to send back to the model."""
    raw = args.get("questions")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_QUESTIONS:
        return f"questions must be a list of 1 to {MAX_QUESTIONS} questions."
    out = []
    for q in raw:
        text = " ".join(str(q.get("question") or "").split()) if isinstance(q, dict) else ""
        if not 3 <= len(text) <= 300:
            return "Each question needs its text (3 to 300 characters)."
        options = q.get("options") or []
        if not isinstance(options, list) or len(options) > 6:
            return "options is a list of at most 6 short answers."
        options = [" ".join(str(o).split())[:80] for o in options]
        out.append({"question": text, "options": [o for o in options if o]})
    form: dict[str, Any] = {"questions": out}
    skip = " ".join(str(args.get("skip") or "").split())[:60]
    return {**form, "skip": skip} if skip else form


QUESTIONS_TOOL = {
    "name": "ask_questions",
    "description": "Ask the person for what you need before you go on: each question gets its own box under your reply, "
    "and they send all the answers at once. Use it when you need words from them (not a pick from a short list: that's "
    "show_buttons) or when you have more than one question, such as the open questions in a plan. Give options when there "
    "are likely answers; they can always type their own. skip: a button for going on without answering, e.g. 'Use your "
    "assumptions'. Only ask what you can't look up or safely assume. Call it once, last, with a short sentence in your "
    "reply saying what it's for; don't repeat the questions there.",
    "input_schema": {
        "type": "object",
        "properties": {
            "questions": {"type": "array", "maxItems": MAX_QUESTIONS, "items": {
                "type": "object",
                "properties": {"question": {"type": "string"},
                               "options": {"type": "array", "maxItems": 6, "items": {"type": "string"},
                                           "description": "Likely answers, a few words each"}},
                "required": ["question"]}},
            "skip": {"type": "string", "description": "The label of a button that sends no answers; leave out when you can't go on without them"},
        },
        "required": ["questions"],
    },
}
_CANT_SEND = (" When they ask you to send an email and you have no tool that sends one, say why first, in plain words: their Gmail "
              "(or Outlook) isn't connected here. If you have connect_account, offer to connect it, so you can send it yourself. "
              "If you don't (a shared Slack channel), tell them to send you 'Connect my Gmail' in a direct message and ask for the "
              "email there. An email button with the draft is the extra, never the whole answer.")
_ASK_KIND = ("ask (a question: tapping opens a text box with it, and what they type comes to you as '<label>: <their words>'. Use it when "
             "the next step needs their own words, e.g. label 'Change the plan', ask 'What should be different?'), ")


def tools_for(a: Any) -> list[dict[str, Any]]:
    """The tools, worded for this agent's app. The same for everyone, so the prompt cache stays warm. An agent with no
    app API (AGENT.md without `api:`) gets only remember, forget and show_buttons."""
    tools = _tools(a)
    if settings().mode == "cloud":  # the Hub's older chat has no boxes to answer in
        tools.append(QUESTIONS_TOOL)
    return tools if a.app_api else [t for t in tools if t["name"] not in APP_TOOLS]


APP_TOOLS = ("load_skill", "api_read", "api_action")


def _tools(a: Any) -> list[dict[str, Any]]:
    boxes = settings().mode == "cloud"
    kinds = BUTTON_KINDS if boxes else tuple(k for k in BUTTON_KINDS if k != "ask")
    app, App, prefix = a.app, a.App, a.api_prefix or "the API root"
    return [
        {
            "name": "load_skill",
            "description": f"Read the guide for one area of {app} (from 'Skills you can load'). It explains how the area "
            "works and lists the exact API calls you may make there, with their inputs. Load it before calling api_read "
            "or api_action in that area. Loaded guides stay available for the rest of the conversation.",
            "input_schema": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Skill name from 'Skills you can load'"}},
                "required": ["name"],
            },
        },
        {
            "name": "api_read",
            "description": f"Look something up in {app}: a GET on an API path listed in a loaded skill, with real ids "
            "filled in and any query string. Runs at once, as the person (their own access). Several independent reads "
            "can be made together.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": f"Path after {prefix}, starting with /"}},
                "required": ["path"],
            },
        },
        {
            "name": "api_action",
            "description": f"Change something in {app}: a POST, PUT, PATCH or DELETE listed in a loaded skill. Nothing "
            "happens yet: the person sees your summary and the details on a Confirm card, and it runs (as them) only if "
            f"they tap Confirm. You then get {App}'s answer.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "method": {"type": "string", "enum": ["POST", "PUT", "PATCH", "DELETE"]},
                    "path": {"type": "string", "description": f"Path after {prefix} with real ids"},
                    "body": {"type": "object", "description": "JSON body exactly as the skill describes; omit when it has none"},
                    "summary": {
                        "type": "string",
                        "description": "One plain sentence saying exactly what will happen, with names (not ids) and the "
                        "key values. Include any price.",
                    },
                },
                "required": ["method", "path", "summary"],
            },
        },
        {
            "name": "remember",
            "description": "Keep a short note about this person for future chats: a lasting preference (how they like "
            "answers, their language, what they call things), their work (areas, price range, client types, goals, hours, "
            "vendors they like, deals they're focused on), or something they ask you to remember. Save it when they mention "
            "it; they don't have to ask. Not what the app already keeps, not one-off facts from a lookup, and never "
            "passwords, keys or card numbers. Your notes come with their questions.",
            "input_schema": {
                "type": "object",
                "properties": {"note": {"type": "string", "description": "One plain sentence, at most 300 characters"}},
                "required": ["note"],
            },
        },
        {
            "name": "forget",
            "description": "Delete one of your notes about this person (when they ask, or it's no longer true).",
            "input_schema": {
                "type": "object",
                "properties": {"note_id": {"type": "string", "description": "The note's id from the list at the top"}},
                "required": ["note_id"],
            },
        },
        {
            "name": "show_buttons",
            "description": "Show tappable buttons under your reply. Use it whenever the person has to pick from a short "
            "list (which listing, which form, a package, yes or no) instead of making them type, and to hand over a link. "
            "Each button has a label and exactly one of: reply (tapping sends this text as their next message), open (a "
            f"page of {app} like /reels, or an https:// link), copy (copies the text), text (opens their phone's text "
            "message app with this message), " + (_ASK_KIND if boxes else "") + "email (opens a ready email: these are its words, the whole body; add subject, and to, the address it goes to). Call it once, "
            "last, with your question or result written in your reply." + (_CANT_SEND if boxes else ""),
            "input_schema": {
                "type": "object",
                "properties": {
                    "buttons": {
                        "type": "array",
                        "maxItems": 12,
                        "items": {
                            "type": "object",
                            "properties": {k: {"type": "string"} for k in ("label", *kinds, "subject", "to")},
                            "required": ["label"],
                        },
                    }
                },
                "required": ["buttons"],
            },
        },
    ]


IMAGE_TOOL = {
    "name": "make_image",
    "description": "Make a new picture, or edit one the person attached (or one you made earlier in this chat): change "
    "colors, remove or add things, restyle it, put it in a new scene. Nothing happens yet: the person sees your summary "
    "on a Confirm card, and the image is made only if they tap Confirm (each one costs money). You then get the new "
    "file, and the chat shows it under your reply, with a Download button: don't write a link to it. Write the prompt as a full description of the picture wanted; for an "
    "edit, say exactly what to change and what to keep.",
    "input_schema": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "What the picture should look like (or what to change), 3 to 2000 characters"},
            "image": {"type": "string", "description": "To edit: the id of the image (from the attached files, or an image you made). Omit for a new picture"},
            "name": {"type": "string", "description": "File name for the result, without the extension"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card, e.g. 'Make a watercolor of a lighthouse at dusk.'"},
        },
        "required": ["prompt", "summary"],
    },
}


NEW_UUID = "$new_uuid"


def fill_ids(value: Any, call_id: str) -> Any:
    """Each "$new_uuid" in a body becomes a fresh UUID. Derived from the tool call id, so re-running this step after
    Confirm (LangGraph replays the node) gives the same ids, and an order is never placed twice."""
    n = 0

    def walk(v: Any) -> Any:
        nonlocal n
        if v == NEW_UUID:
            n += 1
            return str(uuid.uuid5(uuid.NAMESPACE_URL, f"kohda:{call_id}:{n}"))
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    return walk(value)


def tool_result(call_id: str, text: str, error: bool = False, artifact: Any = None) -> ToolMessage:
    return ToolMessage(content=text, tool_call_id=call_id, status="error" if error else "success", artifact=artifact)


RAG_TOOLS = ("search_knowledge", "get_document", "search_memories")
