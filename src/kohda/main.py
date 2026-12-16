"""Kohda's HTTP API. Only the Node backend calls it: browsers never reach Kohda directly.

Every request carries:
  X-Kohda-Key      the shared service key (KOHDA_SERVICE_KEY on both sides)
  X-Kohda-User     base64url JSON {id, name, email, role, languages?}: the signed-in person, checked by Node
  X-Kohda-Forward  base64url JSON of the person's cookie / authorization / x-spacematch-client headers, so Kohda's
                   calls to the app's API run as them
  X-Kohda-Channel  optional: web | slack_dm | slack_channel | coding (what knowledge and memory may be used: rag/access.py)

RAG routes (memories, feedback, knowledge admin): rag/routes.py.

Routes (mirrors /api/v1/assistant/* on Node):
  GET    /health
  GET    /status
  GET    /threads                     GET /threads/{id}           DELETE /threads/{id}
  POST   /ask {text, threadId?}       POST /threads/{id}/confirm  POST /threads/{id}/cancel
  GET    /admin/actions               GET /admin/usage?days=30    (admins)
  GET    /admin/settings              PUT /admin/settings {…}     (admins; the fields are rules.py's Rules)

With Accept: text/event-stream, /ask and /confirm answer as they go: events {type: "text" | "steps"}, then
{type: "done", thread} (the same JSON they otherwise return) or {type: "error", error}.
"""

import asyncio
import base64
import binascii
import hmac
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import APIKeyHeader
from langchain_anthropic import ChatAnthropic
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from . import api
from . import docs as api_docs
from .agent import build_graph
from .api import Caller
from .config import settings
from .rag import routes as rag_routes
from .rag import runtime as rag_runtime
from .rules import Rules
from .service import KohdaError, Service
from .skills import clean_languages, load_all
from .store import MemoryStore, PostgresStore

log = logging.getLogger("kohda")
CHANNELS = ("web", "slack_dm", "slack_channel", "coding")


def make_model() -> ChatAnthropic:
    s = settings()
    return ChatAnthropic(
        model=s.model,
        api_key=s.anthropic_api_key or "missing",
        max_tokens=s.max_tokens,
        output_config={"effort": s.effort},
        # Claude's thinking is tied to the instructions and tools it was written under, and is refused (400) when they
        # differ. A saved chat meets new ones every time Kohda's skills or prompt are updated, so there the old thinking
        # is dropped instead. Within one version chats only ever grow at the end, so nothing is dropped
        # (test_requests_only_append). adaptive is already the default.
        thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
        betas=["thinking-binding-controls-2026-08-01"],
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
        await rag_runtime.start(pool)  # before the graph: it adds the knowledge tools. Off unless RAG_ENABLED=true.
    else:
        log.warning("KOHDA_DATABASE_URL is not set: chats are kept in memory and lost on restart.")
        store, checkpointer = MemoryStore(), InMemorySaver()
    app.state.checkpointer = checkpointer
    app.state.service = Service(build_graph(app.state.model_factory(), checkpointer), store)
    try:
        yield
    finally:
        await rag_runtime.stop()
        await api.close()
        if pool is not None:
            await pool.close()


PING_SECONDS = 15  # a comment line this often keeps proxies from closing a quiet stream
_running: set[asyncio.Task] = set()  # asyncio only keeps weak references to tasks


def wants_stream(request: Request) -> bool:
    return "text/event-stream" in request.headers.get("accept", "")


async def streamed(work: Callable[[Callable[[dict], None]], Awaitable[dict]]) -> StreamingResponse:
    """Run `work` and send its events as they come. It runs in its own task: if the person closes the page, the answer
    (or the change they confirmed) still finishes and is in the chat when they come back. A refusal before anything
    starts (daily limit, unknown chat) is raised as a normal error response."""
    queue: asyncio.Queue[dict] = asyncio.Queue()

    async def run() -> None:
        try:
            queue.put_nowait({"type": "done", "thread": await work(queue.put_nowait)})
        except KohdaError as error:
            queue.put_nowait({"type": "error", "status": error.status, "error": {"code": error.code, "message": error.message, "details": error.details}})
        except Exception:
            log.exception("A streamed answer failed")
            queue.put_nowait({"type": "error", "status": 500, "error": {"code": "internal", "message": "Something went wrong. Try again."}})

    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)

    first = await queue.get()
    if first["type"] == "error":
        e = first["error"]
        raise KohdaError(first["status"], e["code"], e["message"], e.get("details"))

    async def events():
        event = first
        while True:
            yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            if event["type"] in ("done", "error"):
                return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), PING_SECONDS)
                    break
                except TimeoutError:
                    yield ": waiting\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def create_app(model_factory=make_model) -> FastAPI:
    # KOHDA_DOCS=true → Swagger UI at /docs, for the app's admins only (docs.py adds it, behind a sign-in).
    app = FastAPI(title="Kohda", description=api_docs.DESCRIPTION, openapi_tags=api_docs.TAGS, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.model_factory = model_factory

    @app.exception_handler(KohdaError)
    async def kohda_error(_request: Request, error: KohdaError):
        return JSONResponse({"error": {"code": error.code, "message": error.message, "details": error.details}}, status_code=error.status)

    @app.get("/health", tags=["System"], summary="Is Kohda up")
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

    # Security schemes rather than plain headers, so Swagger fills them in once (Authorize) instead of on every route.
    key_header = APIKeyHeader(name="X-Kohda-Key", scheme_name="X-Kohda-Key", auto_error=False,
                              description="The shared service key (KOHDA_SERVICE_KEY).")
    user_header = APIKeyHeader(name="X-Kohda-User", scheme_name="X-Kohda-User", auto_error=False,
                               description='base64url JSON {"id", "name", "email", "role", "languages"?}: the person, as Node checked them.')
    forward_header = APIKeyHeader(name="X-Kohda-Forward", scheme_name="X-Kohda-Forward", auto_error=False,
                                  description="Optional. base64url JSON of the person's cookie / authorization headers.")
    channel_header = APIKeyHeader(name="X-Kohda-Channel", scheme_name="X-Kohda-Channel", auto_error=False,
                                  description="Optional. web | slack_dm | slack_channel | coding.")

    async def caller(
        x_kohda_key: Annotated[str | None, Depends(key_header)] = None,
        x_kohda_user: Annotated[str | None, Depends(user_header)] = None,
        x_kohda_forward: Annotated[str | None, Depends(forward_header)] = None,
        x_kohda_channel: Annotated[str | None, Depends(channel_header)] = None,
    ) -> Caller:
        key = settings().service_key
        if not key or not x_kohda_key or not hmac.compare_digest(key.encode(), x_kohda_key.encode()):
            raise KohdaError(401, "unauthorized", "Unknown caller.")
        user = _decode(x_kohda_user, "user")
        forward = _decode(x_kohda_forward, "forwarded headers") if x_kohda_forward else {}
        if not isinstance(user, dict) or not all(isinstance(user.get(k), str) and user.get(k) for k in ("id", "email", "role")):
            raise KohdaError(401, "unauthorized", "Bad user.")
        headers = {str(k).lower(): str(v) for k, v in (forward or {}).items() if isinstance(v, str)}
        # Where the question comes from (Node says; anything unknown counts as the Hub's own chat).
        channel = x_kohda_channel if x_kohda_channel in CHANNELS else "web"
        return Caller(id=user["id"], name=str(user.get("name") or user["email"]), email=user["email"], role=user["role"], headers=headers,
                      channel=channel, languages=clean_languages(user.get("languages")))

    def admin(c: Annotated[Caller, Depends(caller)]) -> Caller:
        if not c.is_admin:
            raise KohdaError(403, "forbidden", "Admins only.")
        return c

    def staff(c: Annotated[Caller, Depends(caller)]) -> Caller:
        if not c.is_staff:
            raise KohdaError(403, "forbidden", "Staff only.")
        return c

    app.include_router(rag_routes.router(caller, admin, staff))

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

    @app.get("/status", tags=["Chat"], summary="The person's allowance and what Kohda can do")
    async def status(c: Who, svc: Svc):
        return await svc.status(c)

    @app.get("/threads", tags=["Threads"], summary="List the person's conversations")
    async def threads(c: Who, svc: Svc):
        return await svc.list_threads(c)

    @app.get("/threads/{thread_id}", tags=["Threads"], summary="Read one conversation")
    async def thread(thread_id: str, c: Who, svc: Svc):
        return await svc.thread(c, thread_id)

    @app.delete("/threads/{thread_id}", tags=["Threads"], summary="Delete a conversation")
    async def delete_thread(thread_id: str, c: Who, svc: Svc, request: Request):
        return await svc.delete(c, thread_id, request.app.state.checkpointer)

    @app.post("/ask", tags=["Chat"], summary="Ask Kohda (JSON, or a stream with Accept: text/event-stream)")
    async def ask(body: AskBody, c: Who, svc: Svc, request: Request):
        files = [a.model_dump() for a in body.attachments]
        if wants_stream(request):
            return await streamed(lambda emit: svc.ask(c, body.text, body.threadId, files, emit))
        return await svc.ask(c, body.text, body.threadId, files)

    @app.post("/threads/{thread_id}/confirm", tags=["Threads"], summary="Confirm the proposed change (can stream)")
    async def confirm(thread_id: str, c: Who, svc: Svc, request: Request):
        if wants_stream(request):
            return await streamed(lambda emit: svc.confirm(c, thread_id, emit))
        return await svc.confirm(c, thread_id)

    @app.post("/threads/{thread_id}/cancel", tags=["Threads"], summary="Cancel the proposed change")
    async def cancel(thread_id: str, c: Who, svc: Svc):
        return await svc.cancel(c, thread_id)

    @app.get("/admin/actions", tags=["Admin"], summary="Action log")
    async def admin_actions(_: Annotated[Caller, Depends(admin)], svc: Svc):
        return {"rows": await svc.action_log()}

    @app.get("/admin/usage", tags=["Admin"], summary="Usage and cost over N days")
    async def admin_usage(_: Annotated[Caller, Depends(admin)], svc: Svc, days: Annotated[int, Query(ge=1, le=365)] = 30):
        return await svc.usage(days)

    @app.get("/admin/keys", tags=["Admin"], summary="Kohda's keys (last 4 only) and spend over N days")
    async def admin_keys(_: Annotated[Caller, Depends(admin)], svc: Svc, days: Annotated[int, Query(ge=1, le=31)] = 30):
        return await svc.key_status(days)

    @app.get("/admin/settings", tags=["Admin"], summary="Read Kohda's settings")
    async def admin_settings(_: Annotated[Caller, Depends(admin)], svc: Svc):
        return await svc.rules()

    @app.put("/admin/settings", tags=["Admin"], summary="Save Kohda's settings")
    async def save_settings(body: Rules, c: Annotated[Caller, Depends(admin)], svc: Svc):
        return await svc.save_rules(c, body)

    if settings().docs:
        api_docs.install(app)
    return app


app = create_app()


def run() -> None:
    import os

    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("kohda.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
