"""GET /health: is Kohda up (Render's health check), and which commit it runs. No sign-in."""

import os

from fastapi import APIRouter

from kohda.api.tracing import TracedRoute

router = APIRouter(tags=["System"], route_class=TracedRoute)


@router.get("/health", summary="Is Kohda up")
async def health():
    """`{"ok": true, "commit": …}` while the process is up. No headers needed. Render's health check.

    `commit` is the git commit Render deployed (RENDER_GIT_COMMIT; null elsewhere): after the Coding desk merges a
    Kohda change, it waits for this to include the merge before saying the change is live."""
    return {"ok": True, "commit": os.environ.get("RENDER_GIT_COMMIT") or None}
