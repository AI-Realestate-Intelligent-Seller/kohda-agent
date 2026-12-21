"""GET /health: is Kohda up (Render's health check), and which commit it runs. No sign-in.
GET /theme: the chat panel's colors, from the agent folder's THEME.md (docs/theme-installation.md)."""

import os

from fastapi import APIRouter

from kohda.api.deps import Who
from kohda.api.tracing import TracedRoute
from kohda.theme.loader import load_theme

router = APIRouter(tags=["System"], route_class=TracedRoute)


@router.get("/health", summary="Is Kohda up")
async def health():
    """`{"ok": true, "commit": …}` while the process is up. No headers needed. Render's health check.

    `commit` is the git commit Render deployed (RENDER_GIT_COMMIT; null elsewhere): after the Coding desk merges a
    Kohda change, it waits for this to include the merge before saying the change is live."""
    return {"ok": True, "commit": os.environ.get("RENDER_GIT_COMMIT") or None}


@router.get("/theme", summary="The chat panel's colors")
async def theme(_who: Who):
    """The app's theme as THEME.md gives it (read once at startup), or `null` when the agent folder has none (the
    panel keeps its own look). `{light, dark, radius, font, font_heading, dark_selector}`: `light` and `dark` hold
    accent, on_accent, accent_hover, accent_soft, header, on_header, background, foreground, surface, border, muted as
    hex; `dark` and the others may be null. Made by `uv run kohda-theme scan`."""
    return load_theme()
