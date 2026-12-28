"""The welcome questions after signing up. POST /onboarding saves the answers, makes the first workspace (unless an
invite already brought them into one) and marks the person as welcomed. Every answer but the workspace's name is
optional. Kohda reads the answers with each question in chat (chat/about.py) and Home builds the first steps from them."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud.models import TERMS_VERSION, User
from kohda.cloud.security import Me, Repo
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError

router = APIRouter(prefix="/onboarding", tags=["Sign-in"], route_class=TracedRoute)

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]


class About(BaseModel):
    role: Short = ""
    coding: Literal["", "none", "some", "developer"] = ""
    industry: Short = ""
    goals: list[Short] = Field(default_factory=list, max_length=3)
    timeSink: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    tools: list[Short] = Field(default_factory=list, max_length=30)


class Finish(BaseModel):
    about: About = Field(default_factory=About)
    workspaceName: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    teamSize: Literal["", "1", "2-5", "6-20", "21-100", "100+"] = ""
    acceptTerms: bool = False


@router.post("", summary="Finish the welcome questions")
async def finish(body: Finish, me: Me, r: Repo):
    if me.panel_project:
        raise KohdaError(404, "not_found", "Not found.")
    spaces = await r.workspaces(me.id)
    if me.onboarded:  # sent twice
        return {"workspaceId": spaces[0].id if spaces else None}
    if not me.terms_accepted and not body.acceptTerms:
        raise KohdaError(400, "terms", "Accept the Terms and Conditions to go on.")
    name = " ".join(body.workspaceName.split())
    if not spaces and not name:
        raise KohdaError(400, "workspace_name", "Give your workspace a name.")
    ws = await r.finish_onboarding(me.id, body.about.model_dump(), None if spaces else name,
                                   {"teamSize": body.teamSize, "industry": body.about.industry}, TERMS_VERSION)
    return {"workspaceId": ws or spaces[0].id}


CODING = {"none": "doesn't code: plain words, no code or jargon unless they ask", "some": "knows some code",
          "developer": "a developer: technical detail is welcome"}


def about_note(me: User) -> str:
    """Their answers in a line or two, for the top of a question."""
    a = me.about or {}
    parts = [f"{label}: {value}" for label, value in (
        ("role", a.get("role")), ("coding", CODING.get(a.get("coding") or "")), ("industry", a.get("industry")),
        ("wants Kohda for", ", ".join(a.get("goals") or [])), ("what takes most of their time", a.get("timeSink")),
        ("tools they use", ", ".join(a.get("tools") or []))) if value]
    return "; ".join(parts)


def note_reader(r):
    async def read(caller: Caller) -> str:
        if caller.channel in ("panel", "slack_channel"):  # an app's own user, or where others read the answer
            return ""
        user = await r.user(caller.id.partition(":")[2])
        return about_note(user) if user else ""
    return read
