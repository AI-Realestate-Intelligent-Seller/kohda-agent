"""GET /health: is Kohda up (Render's health check). No sign-in."""

from fastapi import APIRouter

from kohda.api.tracing import TracedRoute

router = APIRouter(tags=["System"], route_class=TracedRoute)


@router.get("/health", summary="Is Kohda up")
async def health():
    """Always `{"ok": true}` while the process is up. No headers needed. Render's health check."""
    return {"ok": True}
