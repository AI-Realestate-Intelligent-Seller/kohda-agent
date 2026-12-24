"""Kohda's FastAPI app: startup and shutdown (lifespan), and the app itself (create_app).

Routes live in api/routes/ (they mirror /api/v1/assistant/* on Node); who may call them in api/security.py.
Run with `kohda` (uvicorn kohda.main:app).
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from langgraph.checkpoint.memory import InMemorySaver

from kohda.agent_folder.skills import load_all
from kohda.api import docs as api_docs
from kohda.api.routes import HUB_ONLY, ROUTERS
from kohda.api.tracing import RequestLog
from kohda.chat.admin import AdminService
from kohda.chat.service import ChatService
from kohda.cloud import app as cloud_app
from kohda.code import github as code_github
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.core.trace import setup as setup_logs
from kohda.graph.builder import build_graph
from kohda.graph.model import make_model
from kohda.hub import client as hub_api
from kohda.rag import runtime as rag_runtime
from kohda.storage.store import MemoryStore, PostgresStore
from kohda.theme.loader import describe as describe_theme
from kohda.theme.loader import load_theme

log = logging.getLogger("kohda")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = settings()
    agent, skills = load_all()  # fail fast on a broken AGENT.md or skill file
    theme = load_theme()  # and on a broken THEME.md (the chat panel's colors: GET /theme)
    log.info("Kohda: %s for %s (%s), %d skills, model %s, %s logs (%s), theme: %s", agent.name, agent.app, s.agent_path.name, len(skills),
             s.model, s.env, logging.getLevelName(logging.getLogger("kohda").level), describe_theme(theme))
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
    if s.mode == "cloud":
        await cloud_app.start(app, pool)
    app.state.checkpointer = checkpointer
    app.state.service = ChatService(build_graph(app.state.model_factory(), checkpointer), store)
    app.state.admin = AdminService(store)
    try:
        yield
    finally:
        if s.mode == "cloud":
            await cloud_app.stop()
        await rag_runtime.stop()
        await hub_api.close()
        await code_github.close()
        if pool is not None:
            await pool.close()


async def kohda_error(request: Request, error: KohdaError) -> JSONResponse:
    # A refusal Kohda meant to give (bad input, a limit, not allowed): one line, no stack trace.
    log.log(logging.WARNING if error.status >= 500 else logging.INFO, "refused %s %s: %s %s (%s)", request.method, request.url.path,
            error.status, error.code, error.message)
    return JSONResponse({"error": {"code": error.code, "message": error.message, "details": error.details}}, status_code=error.status)


def create_app(model_factory=make_model) -> FastAPI:
    setup_logs(settings().env, settings().log_level)  # here, not in run(): Docker starts uvicorn on this module directly
    # KOHDA_DOCS=true → Swagger UI at /docs, for the app's admins only (api/docs.py adds it, behind a sign-in).
    app = FastAPI(title="Kohda", description=api_docs.DESCRIPTION, openapi_tags=api_docs.TAGS, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.model_factory = model_factory
    app.add_exception_handler(KohdaError, kohda_error)
    app.add_middleware(RequestLog)  # a request id on every log line, and one line in and one out per request
    cloud = settings().mode == "cloud"
    for router in ROUTERS:
        # Cloud mode: no Hub-wide admin pages (action log, usage, saved rules) or knowledge admin: they aren't per workspace yet.
        if not (cloud and router in HUB_ONLY):
            app.include_router(router)
    if cloud:
        cloud_app.install(app)  # sign-in, workspaces, CORS, and the workspace member on every chat route
    if settings().docs and not cloud:
        api_docs.install(app)
    return app


app = create_app()


def run() -> None:
    import os

    import uvicorn

    uvicorn.run("kohda.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
