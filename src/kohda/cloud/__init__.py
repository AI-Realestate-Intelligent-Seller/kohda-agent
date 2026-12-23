"""Standalone Kohda (KOHDA_MODE=cloud): its own accounts, sign-in and workspaces, for the web app in web/.

  migrations/   numbered SQL for the `cloud` schema, applied by `uv run kohda-cloud migrate`
  models.py     User, Workspace, Member, Session
  repository.py where they are kept: Postgres (KOHDA_DATABASE_URL) or memory (tests, quick local runs)
  oauth.py      sign-in with Google and GitHub
  tokens.py     session tokens and the signed sign-in state
  security.py   who is asking: the session cookie, and the workspace (X-Kohda-Workspace) for chat routes
  routes/       /auth/* and /workspaces/*
  app.py        how main.create_app wires all of it in cloud mode

In cloud mode the chat engine is the same as in hub mode. The Caller for a chat is the workspace member: its id is
"<workspace id>:<user id>", so threads, usage, limits and notes are kept per person per workspace without the engine
knowing about workspaces. Plan: docs/standalone-kohda-plan.md.
"""
