"""Kohda's HTTP API. Only the Node backend calls it: browsers never reach Kohda directly.

Every request carries:
  X-Kohda-Key      the shared service key (KOHDA_SERVICE_KEY on both sides)
  X-Kohda-User     base64url JSON {id, name, email, role}: the signed-in person, checked by Node
  X-Kohda-Forward  base64url JSON of the person's cookie / authorization / x-spacematch-client headers, so Kohda's
                   calls to the app's API run as them

Routes (mirrors /api/v1/assistant/* on Node):
  GET    /health
  GET    /status
  GET    /threads                     GET /threads/{id}           DELETE /threads/{id}
  POST   /ask {text, threadId?}       POST /threads/{id}/confirm  POST /threads/{id}/cancel
  GET    /admin/actions               GET /admin/usage?days=30    (admins)
"""

import base64
import binascii
import hmac
import json
import logging
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from langchain_anthropic import ChatAnthropic
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from . import api
from .agent import build_graph
from .config import settings
from .api import Caller
from .service import KohdaError, Service
from .skills import load_all
from .store import MemoryStore, PostgresStore

log = logging.getLogger("kohda")


def make_model() -> ChatAnthropic:
    s = settings()
    return ChatAnthropic(
        model=s.model,
        api_key=s.anthropic_api_key or "missing",
        max_tokens=s.max_tokens,
        output_config={"effort": s.effort},
        max_retries=2,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = settings()
    agent, skills = load_all()  # fail fast on a broken AGENT.md or skill file
    log.info("Kohda: %s for %s (%s), %d skills, model %s", agent.name, agent.app, s.agent_path.name, len(skills), s.model)
    pool = None
    if s.database_url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        pool = AsyncConnectionPool(
            s.database_url,
            open=False,
            max_size=10,
            # prepare_threshold=None: never prepare statements, so setup SQL can run several commands and it works through Supabase's pooler too. search_path: LangGraph's tables go in `kohda`.
            kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row,
                    "options": "-c search_path=kohda,public"},
        )
        await pool.open()
        store = PostgresStore(pool)
        await store.setup()
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()
    else:
        log.warning("KOHDA_DATABASE_URL is not set: chats are kept in memory and lost on restart.")
        store, checkpointer = MemoryStore(), InMemorySaver()
    app.state.checkpointer = checkpointer
    app.state.service = Service(build_graph(app.state.model_factory(), checkpointer), store)
    try:
        yield
    finally:
        await api.close()
        if pool is not None:
            await pool.close()


def create_app(model_factory=make_model) -> FastAPI:
    app = FastAPI(title="Kohda", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.model_factory = model_factory

    @app.exception_handler(KohdaError)
    async def kohda_error(_request: Request, error: KohdaError):
        return JSONResponse({"error": {"code": error.code, "message": error.message, "details": error.details}}, status_code=error.status)

    @app.get("/health")
    async def health():
        return {"ok": True}

    # ---- who is asking

    def _decode(raw: str | None, what: str) -> Any:
        if not raw:
            raise KohdaError(401, "unauthorized", f"Missing {what}.")
        try:
            return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        except (binascii.Error, ValueError) as error:
            raise KohdaError(401, "unauthorized", f"Bad {what}.") from error

    async def caller(
        x_kohda_key: Annotated[str | None, Header()] = None,
        x_kohda_user: Annotated[str | None, Header()] = None,
        x_kohda_forward: Annotated[str | None, Header()] = None,
    ) -> Caller:
        key = settings().service_key
        if not key or not x_kohda_key or not hmac.compare_digest(key.encode(), x_kohda_key.encode()):
            raise KohdaError(401, "unauthorized", "Unknown caller.")
        user = _decode(x_kohda_user, "user")
        forward = _decode(x_kohda_forward, "forwarded headers") if x_kohda_forward else {}
        if not isinstance(user, dict) or not all(isinstance(user.get(k), str) and user.get(k) for k in ("id", "email", "role")):
            raise KohdaError(401, "unauthorized", "Bad user.")
        headers = {str(k).lower(): str(v) for k, v in (forward or {}).items() if isinstance(v, str)}
        return Caller(id=user["id"], name=str(user.get("name") or user["email"]), email=user["email"], role=user["role"], headers=headers)

    def admin(c: Annotated[Caller, Depends(caller)]) -> Caller:
        if not c.is_admin:
            raise KohdaError(403, "forbidden", "Admins only.")
        return c

    def service(request: Request) -> Service:
        return request.app.state.service

    Who = Annotated[Caller, Depends(caller)]
    Svc = Annotated[Service, Depends(service)]

    class Attachment(BaseModel):
        id: str = Field(min_length=1, max_length=160, pattern=r"^[\w:.-]+$")
        name: str = Field(min_length=1, max_length=180)
        mimeType: str = Field(min_length=3, max_length=100, pattern=r"^[\w.+-]+/[\w.+-]+$")
        size: int | None = Field(default=None, ge=0)

    class AskBody(BaseModel):
        text: str = Field(min_length=1, max_length=4000)
        threadId: str | None = Field(default=None, max_length=64)
        attachments: list[Attachment] = Field(default_factory=list, max_length=10)

    @app.get("/status")
    async def status(c: Who, svc: Svc):
        return await svc.status(c)

    @app.get("/threads")
    async def threads(c: Who, svc: Svc):
        return await svc.list_threads(c)

    @app.get("/threads/{thread_id}")
    async def thread(thread_id: str, c: Who, svc: Svc):
        return await svc.thread(c, thread_id)

    @app.delete("/threads/{thread_id}")
    async def delete_thread(thread_id: str, c: Who, svc: Svc, request: Request):
        return await svc.delete(c, thread_id, request.app.state.checkpointer)

    @app.post("/ask")
    async def ask(body: AskBody, c: Who, svc: Svc):
        return await svc.ask(c, body.text, body.threadId, [a.model_dump() for a in body.attachments])

    @app.post("/threads/{thread_id}/confirm")
    async def confirm(thread_id: str, c: Who, svc: Svc):
        return await svc.confirm(c, thread_id)

    @app.post("/threads/{thread_id}/cancel")
    async def cancel(thread_id: str, c: Who, svc: Svc):
        return await svc.cancel(c, thread_id)

    @app.get("/admin/actions")
    async def admin_actions(_: Annotated[Caller, Depends(admin)], svc: Svc):
        return {"rows": await svc.action_log()}

    @app.get("/admin/usage")
    async def admin_usage(_: Annotated[Caller, Depends(admin)], svc: Svc, days: Annotated[int, Query(ge=1, le=365)] = 30):
        return await svc.usage(days)

    return app


app = create_app()


def run() -> None:
    import os

    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("kohda.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
