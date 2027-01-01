"""Cloud mode's part of create_app and lifespan: the sign-in and workspace routes, CORS for the web app, and the
workspace member standing in for the person on every chat route."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kohda.agent_folder.skills import agent
from kohda.agents import service as agents
from kohda.agents.repository import MemoryAgentRepo, PostgresAgentRepo
from kohda.api import security as hub_security
from kohda.chat import about, rules
from kohda.cloud import connections
from kohda.cloud.repository import MemoryCloudRepo, PostgresCloudRepo
from kohda.cloud.routes import ROUTERS
from kohda.cloud.routes.onboarding import note_reader
from kohda.cloud.security import cloud_caller
from kohda.cloud.settings import as_rules, settings_for, workspace_of
from kohda.cloud.uploads import CloudUploads
from kohda.coding import service as coding
from kohda.coding import migrations, previews
from kohda.coding.agent import ManagedAgent
from kohda.coding.repository import MemoryCodingRepo, PostgresCodingRepo
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.database import chat as databases
from kohda.database.repository import MemoryDatabaseRepo, PostgresDatabaseRepo
from kohda.panel import owner as panel_owner
from kohda.panel import service as panels
from kohda.panel.repository import MemoryPanelRepo, PostgresPanelRepo
from kohda.projects import service as projects
from kohda.projects.repository import MemoryProjectRepo, PostgresProjectRepo
from kohda.projects.runner import Runner
from kohda.sequences import service as sequences
from kohda.sequences.repository import MemorySequenceRepo, PostgresSequenceRepo
from kohda.slack import bot as slack_bot
from kohda.slack import cards as slack_cards
from kohda.slack.store import MemorySlackRepo, PostgresSlackRepo
from kohda.cloud.web import WebApp
from kohda.storage import uploads as storage_uploads
from kohda.visitors import service as visitors
from kohda.visitors.repository import MemoryVisitorRepo, PostgresVisitorRepo

log = logging.getLogger("kohda.cloud")


def check_settings() -> None:
    s = settings()
    if not s.session_secret:
        raise RuntimeError("KOHDA_MODE=cloud needs KOHDA_SESSION_SECRET (openssl rand -hex 32).")
    if agent().app_api:
        log.warning("KOHDA_AGENT_DIR=%s works through an app's API; standalone Kohda expects agents/kohda.", s.agent_dir)


def install(app: FastAPI) -> None:
    check_settings()
    app.add_middleware(CORSMiddleware, allow_origins=[settings().web_url.rstrip("/")], allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "Accept", "X-Kohda-Workspace"],
                       expose_headers=["Content-Disposition", "X-File-Type"])
    for router in ROUTERS:
        app.include_router(router)
    app.dependency_overrides[hub_security.caller] = cloud_caller
    if settings().web_dir:
        app.add_middleware(WebApp, folder=settings().web_dir)  # last = outermost


async def start(app: FastAPI, pool: Any | None) -> None:
    """Called from main.lifespan once the database pool is open (None = in memory)."""
    repo = PostgresCloudRepo(pool) if pool is not None else MemoryCloudRepo()
    problem = await repo.ready()
    if problem:
        raise RuntimeError(problem)
    if pool is None:
        log.warning("Cloud mode without KOHDA_DATABASE_URL: accounts and workspaces are kept in memory and lost on restart.")
    app.state.cloud = repo
    storage_uploads.use(CloudUploads(repo))
    connections.use(repo)  # the chat's Google and GitHub tools reach the person's connection through it  # attachments and sandbox files live in standalone Kohda's own database

    async def workspace_rules(caller: Caller) -> dict | None:
        ws = workspace_of(caller)
        return as_rules(settings_for(await repo.workspace_settings(ws), caller.panel_project)) if ws else None

    rules.use_workspace_rules(workspace_rules)  # each workspace's Settings page decides its limits and tools

    about.use_reader(note_reader(repo))  # the welcome answers go with each chat

    # Projects (Phase 3): onboarding repos. Runs left half-done by a restart are marked interrupted first.
    project_repo = PostgresProjectRepo(pool) if pool is not None else MemoryProjectRepo()
    runner = Runner(project_repo, app.state.model_factory)
    await runner.recover()
    projects.use(project_repo, runner)
    # Coding desk (Phase 4): tasks sync with their Managed Agents session whenever the page reads them.
    coding.use(PostgresCodingRepo(pool) if pool is not None else MemoryCodingRepo(), ManagedAgent())
    migrations.use(pool)
    previews.use(previews.PostgresPreviewRepo(pool) if pool is not None else previews.MemoryPreviewRepo())
    # The chat panel in onboarded apps (Phase 5): its users live in cloud.users as kind 'panel'.
    panels.use(PostgresPanelRepo(pool) if pool is not None else MemoryPanelRepo(repo))
    panel_owner.use(repo)
    # Kohda on a project's public website, for people who aren't signed in.
    visitors.use(PostgresVisitorRepo(pool) if pool is not None else MemoryVisitorRepo(), app.state.model_factory)
    # An app's own database, connected to its project by an owner or admin.
    databases.use(PostgresDatabaseRepo(pool) if pool is not None else MemoryDatabaseRepo())
    # Agents people saved, and which chats were started with one.
    agents.use(PostgresAgentRepo(pool) if pool is not None else MemoryAgentRepo(), repo)
    # Slack (Phase 6): the bot's workspaces and threads. Each Slack thread is a chat of the member who started it.
    slack_bot.use(PostgresSlackRepo(pool) if pool is not None else MemorySlackRepo(), repo)
    # Follow-up emails people approved: sent on their days from their own Gmail.
    sequences.use(PostgresSequenceRepo(pool) if pool is not None else MemorySequenceRepo())
    sequences.resume()
    await slack_cards.resume()  # coding tasks' live cards go on after a restart


async def stop() -> None:
    """Called from main.lifespan on shutdown: onboarding still running stops (it shows as interrupted)."""
    await slack_cards.stop()
    await sequences.stop()
    await visitors.stop()
    found = projects.runner()
    if found:
        await found.stop()
    about.use_reader(None)
    projects.use(None)
    agents.use(None)
    coding.use(None)
    previews.use(None)
    migrations.use(None)
    databases.use(None)
    panels.use(None)
    panel_owner.use(None)
