"""Lob, with the person's own keys: postcards and letters. A free proof (their test key: nothing is printed) and what was
sent run at once; printing and mailing one (their live key, billed by Lob to their account) waits for Confirm.

Kohda lays the piece out itself from plain text, so the Confirm card shows exactly the words that are printed."""

from __future__ import annotations

import html
import re
from typing import Any
from uuid import uuid4

from kohda.cloud.connections import LOB_API
from kohda.connectors.http import ToolError, call, fail, text

ALLOWED = re.compile(r"^/(postcards|letters)(/(psc|ltr)_[A-Za-z0-9]+)?(\?[A-Za-z0-9_\-=&.%\[\]:]*)?$")
ZIP = re.compile(r"^\d{5}(-\d{4})?$")
IMAGE = re.compile(r"^https://[^\s\"'<>()\\]+$")
# size → page with bleed (in), width of the message beside Lob's address block, characters a line, lines
SIZES = {"4x6": (6.25, 4.25, 2.15, 34, 20), "6x9": (9.25, 6.25, 4.4, 58, 26), "6x11": (11.25, 6.25, 6.3, 84, 26)}
LETTER_LINES, LETTER_WIDTH = 34, 88
NO_LIVE = ("Only their Lob test key is connected, so nothing can be printed or mailed yet. They add their live key where they "
           "connected Lob (connect_account opens the form here). A proof (lob_proof) works now.")

_PERSON = {"type": "object", "properties": {
    "name": {"type": "string", "description": "Up to 40 characters"}, "line1": {"type": "string"}, "line2": {"type": "string"},
    "city": {"type": "string"}, "state": {"type": "string", "description": "Two letters"}, "zip": {"type": "string"}},
    "required": ["name", "line1", "city", "state", "zip"]}
_PIECE: dict[str, Any] = {
    "kind": {"type": "string", "enum": ["postcard", "letter"]},
    "to": {**_PERSON, "description": "Who gets it (a US address)"},
    "from": {**_PERSON, "description": "The return address. Ask for it if you don't know it"},
    "headline": {"type": "string", "description": "Postcard front: a few big words, up to 80 characters"},
    "image_url": {"type": "string", "description": "Postcard front: a picture at a public https address (a headline, a picture or both)"},
    "message": {"type": "string", "description": "Plain text, printed as written: the postcard's back, or the whole letter "
                "with its greeting and sign-off. A 4x6 holds about 600 characters, a 6x9 1200, a 6x11 1800, a letter 2000 (one page)"},
    "size": {"type": "string", "enum": list(SIZES), "description": "Postcard size, default 4x6"},
    "use_type": {"type": "string", "enum": ["marketing", "operational"], "description": "Marketing (default), or operational: "
                 "about something they already have with the person, like a bill or an appointment"},
}
_REQUIRED = ["kind", "to", "from", "message"]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "lob_proof",
        "description": "Make a free proof of a postcard or a letter with the person's Lob test key: nothing is printed or "
        "mailed. Gives a link to the PDF (it can take a few seconds to open). Always show them a proof before lob_mail.",
        "input_schema": {"type": "object", "properties": _PIECE, "required": _REQUIRED},
    },
    {
        "name": "lob_mail",
        "description": "Really print and mail one postcard or letter from the person's own Lob account. Lob bills them for "
        "it. Nothing happens yet: they see the details on a Confirm card. Use the very same words and addresses as the "
        "proof they liked. One call per person it goes to. Never say the price: it depends on their Lob plan.",
        "input_schema": {"type": "object", "properties": {
            **_PIECE, "summary": {"type": "string", "description": "One plain sentence for the Confirm card: what is mailed to whom, and that "
                                  "Lob bills them"}},
            "required": [*_REQUIRED, "summary"]},
    },
    {
        "name": "lob_get",
        "description": "What was sent from the person's Lob, and where it is now (dates, tracking): /postcards?limit=10 · "
        "/letters?limit=10 · /postcards/{psc_…} · /letters/{ltr_…}. Lists take limit (max 100). test: true lists the proofs "
        "instead of real mail.",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Path (and query) after https://api.lob.com/v1"}, "test": {"type": "boolean"}},
            "required": ["path"]},
    },
]


def _s(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()


def _lines(message: str, width: int) -> int:
    return sum(max(1, -(-len(line) // width)) for line in message.splitlines())


def _check(args: dict) -> str | None:
    """What's wrong with the piece, before a proof or a Confirm card, or None."""
    if args.get("kind") not in ("postcard", "letter"):
        return "kind must be postcard or letter."
    for key, who in (("to", "The address it goes to"), ("from", "The return address")):
        a = args.get(key)
        if not isinstance(a, dict) or not all(_s(a, k) for k in ("name", "line1", "city", "state", "zip")):
            return f"{who} needs a name, street, city, state and ZIP."
        if len(_s(a, "name")) > 40:
            return f"{who}: Lob prints at most 40 characters of a name."
        if len(_s(a, "line1")) > 64 or len(_s(a, "line2")) > 64:
            return f"{who}: Lob prints at most 64 characters of a street line."
        if not re.fullmatch(r"[A-Za-z]{2}", _s(a, "state")):
            return f"{who}: give the state as two letters."
        if not ZIP.match(_s(a, "zip")):
            return f"{who}: {_s(a, 'zip')} isn't a US ZIP code."
    message = _s(args, "message")
    if not message:
        return "It needs a message."
    if args.get("use_type") not in (None, "", "marketing", "operational"):
        return "use_type must be marketing or operational."
    if args["kind"] == "letter":
        if len(message) > 2000 or _lines(message, LETTER_WIDTH) > LETTER_LINES:
            return "That's too long for a one-page letter (about 2000 characters). Shorten it."
        return "A letter is only its message: leave out headline, image_url and size." if any(
            _s(args, k) for k in ("headline", "image_url", "size")) else None
    if _s(args, "size") and _s(args, "size") not in SIZES:
        return f"size must be one of: {', '.join(SIZES)}."
    if not _s(args, "headline") and not _s(args, "image_url"):
        return "A postcard's front needs a headline or a picture."
    if len(_s(args, "headline")) > 80:
        return "The headline is too long: at most 80 characters."
    if _s(args, "image_url") and not IMAGE.match(_s(args, "image_url")):
        return "image_url must be a public https address of a picture."
    *_, width, lines = SIZES[_s(args, "size") or "4x6"]
    if len(message) > 1800 or _lines(message, width) > lines:
        return "The message is too long for this postcard size. Shorten it, or use a bigger size."
    return None


def _page(width: float, height: float, style: str, body: str) -> str:
    return (f"<html><head><style>*{{box-sizing:border-box;margin:0}}body{{width:{width}in;height:{height}in;"
            f"font-family:Helvetica,Arial,sans-serif;color:#1c1c1c;position:relative}}{style}</style></head><body>{body}</body></html>")


def _piece(args: dict) -> dict[str, Any]:
    def address(a: dict) -> dict[str, str]:
        out = {"name": _s(a, "name"), "address_line1": _s(a, "line1"), "address_line2": _s(a, "line2"),
               "address_city": _s(a, "city"), "address_state": _s(a, "state").upper(), "address_zip": _s(a, "zip"), "address_country": "US"}
        return {k: v for k, v in out.items() if v}

    body: dict[str, Any] = {"to": address(args["to"]), "from": address(args["from"]), "use_type": _s(args, "use_type") or "marketing",
                            "description": f"Kohda {args['kind']} to {_s(args['to'], 'name')}"}
    message = html.escape(_s(args, "message"))
    if args["kind"] == "letter":  # below Lob's address windows at the top of the page
        return {**body, "color": False, "address_placement": "top_first_page", "file": _page(
            8.5, 11, ".m{position:absolute;top:3.3in;left:1in;width:6.5in;font-size:11pt;line-height:1.38;white-space:pre-wrap}",
            f'<div class="m">{message}</div>')}
    size = _s(args, "size") or "4x6"
    width, height, room, *_ = SIZES[size]
    headline, image = html.escape(_s(args, "headline")), html.escape(_s(args, "image_url"))
    big = 30 if size == "4x6" else 44
    if image:
        front = _page(width, height, f"img{{width:{width}in;height:{height}in;object-fit:cover;display:block}}.h{{position:absolute;left:0;"
                      f"right:0;bottom:0;padding:.3in .45in .45in;background:rgba(15,23,32,.78);color:#fff;font-size:{big * .75:.0f}pt;font-weight:bold}}",
                      f'<img src="{image}">' + (f'<div class="h">{headline}</div>' if headline else ""))
    else:
        front = _page(width, height, f"body{{background:#14263d}}.h{{position:absolute;top:0;left:0;width:{width}in;height:{height}in;display:table}}"
                      f".h div{{display:table-cell;vertical-align:middle;text-align:center;padding:.6in;color:#fff;font-size:{big}pt;line-height:1.2;font-weight:bold}}",
                      f'<div class="h"><div>{headline}</div></div>')
    font = 8.5 if size == "4x6" else 10  # left of Lob's address block (bottom right)
    back = _page(width, height, f".m{{position:absolute;top:.35in;left:.35in;width:{room}in;font-size:{font}pt;line-height:1.35;white-space:pre-wrap}}",
                 f'<div class="m">{message}</div>')
    return {**body, "size": size, "front": front, "back": back}


def _fail(res: Any, what: str) -> ToolError:
    if "payment_method" in res.text or "payment method" in res.text.lower():
        return ToolError("Lob can't mail yet: their Lob account needs a verified card or bank account (Lob dashboard › Settings › Billing).")
    return fail(res, what)


async def lob_proof(caller: Any, args: dict) -> str:
    if problem := _check(args):
        raise ToolError(problem)
    res = await call(caller, "lob", "POST", f"{LOB_API}/{args['kind']}s", json=_piece(args), timeout=60.0)
    if res.status_code not in (200, 201):
        raise _fail(res, "Making the proof")
    made = res.json()
    return (f"Proof made (nothing is printed or mailed): {made.get('url')}\nIt opens as a PDF after a few seconds. Show it with a "
            "button, and ask whether to mail it.")


async def lob_mail(caller: Any, args: dict) -> tuple[bool, str]:
    if problem := _check(args):
        return False, problem
    # The same key both times: if Lob did take the first try, the second gets that same piece back, not another one.
    once = {"Idempotency-Key": str(args.get("call") or uuid4().hex)}
    who = _s(args["to"], "name")
    for attempt in (1, 2):
        try:
            res = await call(caller, "lob", "POST", f"{LOB_API}/{args['kind']}s", json=_piece(args), headers=once, timeout=60.0, second=True)
        except ToolError as e:
            if "Couldn't reach" not in str(e):
                return False, str(e)
            if attempt == 2:
                return False, f"Lob didn't answer, so it isn't clear whether the {args['kind']} to {who} went out. Look it up with lob_get before sending it again."
            continue
        if res.status_code >= 500 and attempt == 1:
            continue
        break
    if res.status_code not in (200, 201):
        return False, str(_fail(res, f"Mailing the {args['kind']}"))
    made = res.json()
    return True, (f"Lob took the {args['kind']} to {who} (id {made.get('id')}): it's printed and mailed, and expected around "
                  f"{made.get('expected_delivery_date') or 'a week from now'}. Lob bills their account. PDF: {made.get('url')}")


def _short(m: dict) -> dict[str, Any]:
    events = [{"what": e.get("name"), "when": e.get("time")} for e in m.get("tracking_events") or []]
    out = {"id": m.get("id"), "to": (m.get("to") or {}).get("name"), "address": (m.get("to") or {}).get("address_line1"),
           "description": m.get("description"), "status": m.get("status"), "created": m.get("date_created"), "mailed": m.get("send_date"),
           "expected": m.get("expected_delivery_date"), "cancelled": m.get("deleted"), "tracking": events, "pdf": m.get("url")}
    return {k: v for k, v in out.items() if v}


async def lob_get(caller: Any, args: dict) -> str:
    path = _s(args, "path")
    if not ALLOWED.match(path):
        raise ToolError("That Lob path isn't one Kohda reads. Use the paths in lob_get's description.")
    res = await call(caller, "lob", "GET", f"{LOB_API}{path}", second=not args.get("test"))
    if res.status_code == 404:
        raise ToolError("Lob says that doesn't exist.")
    if res.status_code != 200:
        raise _fail(res, "Reading Lob")
    body = res.json()
    return text([_short(m) for m in body["data"]] if isinstance(body.get("data"), list) else _short(body))


READS = {"lob_proof": lob_proof, "lob_get": lob_get}
CHANGES = {"lob_mail": ("Print and mail with Lob (Lob bills the account)", lob_mail, _check)}
