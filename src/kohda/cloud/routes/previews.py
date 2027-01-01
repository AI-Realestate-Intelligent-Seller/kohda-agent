"""A coding task's preview, for anyone with its link: no sign-in, for an hour (coding/previews.py).

  GET /preview/{token}          the pages, how long the link still works, and the website's chat when the pages have it
  GET /preview/{token}/{name}   one of its files

The files come from a repository: a browser may show them inside the preview, and never runs them."""

from __future__ import annotations

from fastapi import APIRouter, Response

from kohda.api.tracing import TracedRoute
from kohda.coding import previews
from kohda.coding import service as desk
from kohda.core.errors import KohdaError
from kohda.projects import service as projects
from kohda.visitors import service as visitors

router = APIRouter(prefix="/preview", tags=["Previews"], route_class=TracedRoute)


async def _live(token: str) -> previews.Preview:
    found = await previews.repo().by_token(token)
    task = await desk.repo().by_id(found.task_id) if found else None
    if not found or not task or task.status != "ready":
        raise KohdaError(404, "preview_over", "This preview has ended. A link works for one hour, or until the work is approved. "
                         "Open it again from Kohda.")
    return found


@router.get("/{token}", summary="A preview: its pages")
async def read(token: str, response: Response) -> dict:
    found = await _live(token)
    response.headers["Cache-Control"] = "no-store"
    task = await desk.repo().by_id(found.task_id)
    pr = projects.repo()
    project = await pr.project_by_id(task.project_id) if pr and task else None
    site = await visitors.site_of(task.project_id) if task else None
    return {
        "name": project.name if project else "", "title": task.title if task else "",
        "expiresAt": found.expires_at.isoformat() if found.expires_at else None,
        "pages": [{"file": f"page-{i}.html", "path": p["path"], "title": p["title"], "sample": bool(p.get("sample")),
                   # the chat of this very website, never another one a page might name
                   "chat": p["chat"] if p["chat"] and (p["chat"]["kind"] == "panel" or (site and site.public_id == p["chat"]["id"])) else None}
                  for i, p in enumerate(found.pages)],
        "chatPass": visitors.make_pass(site) if site else None,
    }


@router.get("/{token}/{name}", summary="One file of a preview")
async def file(token: str, name: str) -> Response:
    found = await previews.repo().file((await _live(token)).task_id, name)
    if not found:
        raise KohdaError(404, "not_found", "No such file.")
    kind, body = found
    return Response(body, media_type="text/plain; charset=utf-8" if kind == "text/html" else kind, headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex",
        "Access-Control-Allow-Origin": "*",  # fonts ask for it; whoever has the link may read it anyway
        "Content-Security-Policy": "default-src 'none'; sandbox"})
