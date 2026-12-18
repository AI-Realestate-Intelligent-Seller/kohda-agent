"""What routes ask for: the person (any, staff or admin), and the services started in main.lifespan."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from kohda.api import security
from kohda.chat.admin import AdminService
from kohda.chat.service import ChatService
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.core.trace import traced
from kohda.rag.runtime import Rag, rag, status


def chat_service(request: Request) -> ChatService:
    return request.app.state.service


def admin_service(request: Request) -> AdminService:
    return request.app.state.admin


@traced
def rag_runtime() -> Rag:
    """Knowledge search, or 503 when it's off."""
    r = rag()
    if not r:
        raise KohdaError(503, "rag_off", f"Knowledge search is off ({status()['reason']}).")
    return r


Who = Annotated[Caller, Depends(security.caller)]
Staff = Annotated[Caller, Depends(security.staff)]
Admin = Annotated[Caller, Depends(security.admin)]
Chat = Annotated[ChatService, Depends(chat_service)]
AdminSvc = Annotated[AdminService, Depends(admin_service)]
RagOn = Annotated[Rag, Depends(rag_runtime)]
