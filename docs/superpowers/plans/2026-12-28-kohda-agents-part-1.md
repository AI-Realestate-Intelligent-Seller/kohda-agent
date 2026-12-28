# Kohda agents, part 1: build plan

**Goal:** people create, use, edit and share saved agents in standalone Kohda, with no hosting.

**Architecture:** an agent is a row in `cloud.agents`. A new `kohda/agents/` package holds the rules and the chat tools. The graph narrows its tools to the agent's while one is at work.

**Stack:** FastAPI, LangGraph, psycopg; React, RTK Query, shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-12-28-kohda-agents-part-1-design.md`

## Constraints

- Limits: name 60, "Use for" 200, instructions 8,000 characters; 30 private agents per person, 100 shared per workspace.
- Private agents are visible to their creator only. Shared ones are edited, deleted and shared by owners and admins.
- Agents work in web chats only: not in project chats, the app panel or Slack.
- No commits: the working tree holds other unfinished work.

## Review focus

1. A change waits for Confirm while its agent is edited or deleted: the change is never left "running".
2. A shared agent stops being shared: other people's old chats with it stay readable, and a new message says it was removed.
3. Two people edit one agent at once: the second save is refused.
4. The model calls a second agent to get wider tools: refused.
5. Instructions longer than 2,000 characters: the Confirm card shows all of them.

## Tasks

- [x] **1. Storage and rules.** `cloud/migrations/0019_agents.sql`, `agents/models.py`, `agents/repository.py` (Postgres and memory), `agents/service.py`, `agents/ready.py`. Wire into `cloud/app.py` and member removal. Tests: `tests/projects/test_agents_api.py`.
- [x] **2. API.** `cloud/routes/agents.py`: list, read, create, edit, versions, restore, share, delete, add a ready-made one.
- [x] **3. Chat.** `agents/chat.py` (`use_agent`, `read_agent`, `save_agent`, `delete_agent`, the limits); `graph/state.py`, `graph/builder.py`, `chat/service.py` (`agentId` on `/ask`), `chat/presenter.py`. Tests: `tests/projects/test_agents_chat.py`.
- [x] **4. Web.** `features/agents/` (page, form, versions), sidebar link, picker in the chat box, agent name in the chat header, folded long fields on the Confirm card. Test: `agents.test.tsx`.
- [x] **5. Docs and checks.** `agents/kohda/CORE.md`, `docs/standalone-agents.md`, `docs/README.md`; all tests, typecheck, lint, build.
