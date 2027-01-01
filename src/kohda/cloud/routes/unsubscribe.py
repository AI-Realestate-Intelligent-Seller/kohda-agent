"""The unsubscribe link in follow-up emails (sequences/service.py). No sign-in: the link is the person's own.

  GET  /unsubscribe/{token}   a page with one button. Opening it changes nothing: mail scanners open every link.
  POST /unsubscribe/{token}   no more of these emails. The button, and the mail app's own Unsubscribe (RFC 8058)."""

from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from kohda.api.tracing import TracedRoute
from kohda.connectors.http import ToolError
from kohda.sequences import service

router = APIRouter(prefix="/unsubscribe", tags=["Unsubscribe"], route_class=TracedRoute)

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{title}</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;font:16px/1.5 system-ui,sans-serif;background:#f6f6f4;color:#1c1c1a}}
main{{max-width:26rem;margin:1rem;padding:2rem;background:#fff;border:1px solid #e3e3de;border-radius:12px}}
h1{{font-size:1.25rem;margin:0 0 .5rem}}p{{margin:0 0 1.25rem}}p:last-child{{margin:0}}
button{{font:inherit;font-weight:600;padding:.65rem 1.25rem;border:0;border-radius:8px;background:#1c1c1a;color:#fff;cursor:pointer}}
button:focus-visible{{outline:3px solid #7aa7ff;outline-offset:2px}}</style></head><body><main><h1>{title}</h1>{body}</main></body></html>"""


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(title=title, body=body), status, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"})


async def _find(token: str):
    try:
        return await service.repo().by_token(token)
    except ToolError:
        return None


GONE = ("This link doesn't work", "<p>Copy the whole link from the email and try again. You can also reply to the email and ask to stop.</p>", 404)


@router.get("/{token}", summary="The page behind an email's unsubscribe link", response_class=HTMLResponse)
async def ask(token: str) -> HTMLResponse:
    s = await _find(token)
    if not s:
        return _page(*GONE)
    who = escape(s.sender_name or s.account or "this sender")
    return _page("Stop these emails?", f"<p>You won't get any more follow-up emails from {who} or their team.</p>"
                 '<form method="post"><button>Unsubscribe</button></form>')


@router.post("/{token}", summary="Unsubscribe", response_class=HTMLResponse)
async def unsubscribe(token: str) -> HTMLResponse:
    s = await _find(token)
    if not s:
        return _page(*GONE)
    await service.repo().unsubscribe(s.workspace_id, s.to_email)
    return _page("You're unsubscribed", "<p>You won't get any more of these follow-up emails.</p>")
