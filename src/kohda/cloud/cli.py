"""`uv run kohda-cloud …`: standalone Kohda. Settings come from kohda/.env.cloud (or KOHDA_ENV_FILE), never kohda/.env,
so the Hub's Kohda and standalone Kohda keep separate keys and databases.

  serve [--port 8010]   run standalone Kohda (KOHDA_MODE=cloud); --reload for development
  migrate [--dry-run]   create or update the `cloud` schema (accounts, sessions, workspaces) in KOHDA_DATABASE_URL
  status                which migrations are applied
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

ENV_FILE = ".env.cloud"


async def _connect(url: str):
    import psycopg
    from psycopg.rows import dict_row

    return await psycopg.AsyncConnection.connect(url, autocommit=True, prepare_threshold=None, row_factory=dict_row)


async def _main(args: argparse.Namespace) -> None:
    from kohda.cloud import migrate as migrations
    from kohda.core.config import settings

    url = args.database_url or settings().database_url
    if not url:
        sys.exit("Set KOHDA_DATABASE_URL (the standalone Kohda database) or pass --database-url.")
    conn = await _connect(url)
    try:
        if args.command == "migrate":
            names = await migrations.migrate(conn, dry_run=args.dry_run)
            verb = "Would apply" if args.dry_run else "Applied"
            print(f"{verb}: {', '.join(names)}" if names else "Up to date.")
        else:
            done = await migrations.applied(conn)
            for f in migrations.pending_files():
                print(f"{'applied' if f.stem in done else 'pending'}  {f.stem}")
    finally:
        await conn.close()


def _serve(port: int, reload: bool) -> None:
    import uvicorn

    from kohda.core.config import env_file, settings

    if not env_file().is_file():
        sys.exit(f"{env_file()} is missing. Copy .env.cloud.example to it and fill it in.")
    if settings().mode != "cloud":
        sys.exit(f"{env_file().name} must set KOHDA_MODE=cloud.")
    uvicorn.run("kohda.main:app", host="0.0.0.0", port=port, reload=reload)


def run() -> None:
    os.environ.setdefault("KOHDA_ENV_FILE", ENV_FILE)  # before any setting is read
    parser = argparse.ArgumentParser(prog="kohda-cloud", description="Standalone Kohda's database.")
    parser.add_argument("--database-url", default="")
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("migrate", help="create or update the cloud schema")
    m.add_argument("--dry-run", action="store_true")
    sub.add_parser("status", help="which migrations are applied")
    sub.add_parser("coding-setup", help="create or update the coding desk's AI developer at Anthropic (free)")
    serve = sub.add_parser("serve", help="run standalone Kohda")
    serve.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8010")))
    serve.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    if args.command == "serve":
        _serve(args.port, args.reload)
    elif args.command == "coding-setup":
        from kohda.coding.agent import setup

        agent_id, env_id = asyncio.run(setup())
        print(f"Put these in .env.cloud and on Render:\n\nKOHDA_CODING_AGENT_ID={agent_id}\nKOHDA_CODING_ENVIRONMENT_ID={env_id}")
    else:
        asyncio.run(_main(args))
