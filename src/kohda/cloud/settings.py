"""Each workspace's own Kohda settings (Settings page, owner and admins): message limits, web search, reading web
pages, running code, voice. New workspaces start with every option on and no limits. They replace the KOHDA_*
limits for chats in that workspace (chat/rules.py asks through workspace_rules)."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from kohda.core.caller import Caller

Cap = Annotated[int, Field(ge=1, le=10_000)] | None  # None = no limit


class WorkspaceSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    messagesPerDay: Cap = None  # noqa: N815 - per person, a rolling 24 hours
    messagesPerChat: Cap = None  # noqa: N815
    webSearch: bool = True  # noqa: N815
    webFetch: bool = True  # noqa: N815
    sandbox: bool = True  # run code and hand over the files it makes
    voice: bool = True  # Gemini writes out the mic, ElevenLabs reads answers aloud
    images: bool = True  # make and edit images (OpenAI, Gemini as backup), each after Confirm


def workspace_of(caller: Caller) -> str | None:
    """Cloud chat callers are "<workspace id>:<user id>" (cloud/security.py cloud_caller)."""
    ws, sep, _ = caller.id.partition(":")
    return ws if sep and ws.startswith("wsp_") else None


def tighter(ws: WorkspaceSettings, app: WorkspaceSettings) -> WorkspaceSettings:
    """An app's own settings within its workspace's: something is on only when both have it on, and the lower limit wins."""
    out = {}
    for name in WorkspaceSettings.model_fields:
        a, b = getattr(ws, name), getattr(app, name)
        out[name] = a and b if isinstance(a, bool) else min((x for x in (a, b) if x is not None), default=None)
    return WorkspaceSettings(**out)


def app_settings(saved: dict, project_id: str) -> WorkspaceSettings:
    """What an app's admins chose for its chat. Kept with the workspace's settings, under "apps"."""
    return WorkspaceSettings(**(saved.get("apps") or {}).get(project_id, {}))


def settings_for(saved: dict, project_id: str = "") -> WorkspaceSettings:
    """What holds in a chat: the workspace's settings, and in an app's chat panel the app's own too."""
    ws = WorkspaceSettings(**saved)
    return tighter(ws, app_settings(saved, project_id)) if project_id else ws


def as_rules(s: WorkspaceSettings) -> dict:
    """The chat rules (chat/rules.py Rules) these settings stand for."""
    return {"limitsOn": bool(s.messagesPerDay or s.messagesPerChat), "messagesPerDay": s.messagesPerDay,
            "messagesPerChat": s.messagesPerChat, "chatsPerDay": None, "webSearch": s.webSearch, "webFetch": s.webFetch,
            "sandbox": s.sandbox, "images": s.images}
