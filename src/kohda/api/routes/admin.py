"""Kohda's admin pages (admins only): the action log, usage and cost, its keys, and its settings.

GET /admin/actions · GET /admin/usage?days=30 · GET /admin/keys?days=30 · GET /admin/settings · PUT /admin/settings {…}
(the settings fields are chat/rules.py's Rules)"""

from typing import Annotated

from fastapi import APIRouter, Query

from kohda.api.deps import Admin, AdminSvc
from kohda.api.schemas import ADMINS
from kohda.api.tracing import TracedRoute
from kohda.chat.rules import Rules

router = APIRouter(prefix="/admin", tags=["Admin"], route_class=TracedRoute)


@router.get("/actions", summary="Action log", responses=ADMINS)
async def admin_actions(_: Admin, svc: AdminSvc):
    """Every change Kohda proposed or made (latest 300): who, what, status, the app's answer."""
    return {"rows": await svc.action_log()}


@router.get("/usage", summary="Usage and cost over N days", responses=ADMINS)
async def admin_usage(_: Admin, svc: AdminSvc, days: Annotated[int, Query(ge=1, le=365)] = 30):
    """Questions, tokens, searches, RAG usage and estimated cost per day and per person over `days`."""
    return await svc.usage(days)


@router.get("/keys", summary="Kohda's keys (last 4 only) and spend over N days", responses=ADMINS)
async def admin_keys(_: Admin, svc: AdminSvc, days: Annotated[int, Query(ge=1, le=31)] = 30):
    """Which keys Kohda has (Anthropic, Voyage…; last 4 characters only) and spend over `days`."""
    return await svc.key_status(days)


@router.get("/settings", summary="Read Kohda's settings", responses=ADMINS)
async def admin_settings(_: Admin, svc: AdminSvc):
    """The saved settings (limits, web search and fetch, site lists), or the environment defaults if none were saved."""
    return await svc.rules()


@router.put("/settings", summary="Save Kohda's settings", responses=ADMINS)
async def save_settings(body: Rules, c: Admin, svc: AdminSvc):
    """Saves the settings. Saved settings win over the environment variables."""
    return await svc.save_rules(c, body)
