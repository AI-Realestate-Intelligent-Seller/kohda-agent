# Rebuild brief

Give this file, with the rest of `kohda/docs/` and the agent folder, to an AI coding agent to rebuild Kohda. It says
what to build, in what order, and how to know it works. The details live in the linked docs: follow them exactly.
To put the existing Kohda into another app instead of rebuilding it, use [install-in-another-app.md](install-in-another-app.md).

## Goal

A Python service that acts as an assistant inside an existing web app. It answers questions and makes changes through
that app's own REST API, **always as the signed-in person**, and **changes nothing until the person taps Confirm**.
What the assistant knows and may do is defined in Markdown files (an agent folder), not in code.

## Stack

| Part | Choice |
|---|---|
| Language | Python 3.12, managed with `uv` (`pyproject.toml`, `uv.lock`) |
| Web | FastAPI + uvicorn |
| Agent loop | LangGraph (`StateGraph`, `interrupt`, `Command(resume=…)`) |
| Model | Claude through `langchain-anthropic` (`ChatAnthropic`), default `claude-opus-5-5` |
| Storage | Postgres through `psycopg` 3 (async pool) and `langgraph-checkpoint-postgres` |
| Settings | `pydantic-settings`, env prefix `KOHDA_` |
| Files | `pypdf`, `python-docx`, `openpyxl`, `pillow`; Anthropic Files API for images |
| Tests | `pytest` + `pytest-asyncio`, a scripted fake model, a fake app API |
| Deploy | Docker image, Render web service, health check `/health` |

## Build order

Each step should pass its tests before the next one starts.

1. **Settings** (`core/config.py`): every variable in [configuration-and-deploy.md](configuration-and-deploy.md).
2. **Agent folder loader** (`agent_folder/skills.py`): parse `AGENT.md` and `skills/*.md` front matter, fail fast on errors, turn
   endpoint templates into regexes (`{id}` = one segment), `check(method, path, loaded, is_staff)`, `system_prompt()`
   with `core.md` tags ([agent-folder.md](agent-folder.md)).
3. **App API client** (`hub/client.py`, with `Caller` in `core/caller.py`): `Caller`, `call()` returning `(ok, text)` and never raising, `get_json()`,
   `get_bytes()` with a size cap, result trimming and secret-key dropping ([agent-graph.md](agent-graph.md)).
4. **Store** (`storage/store.py`): the `Store` protocol, `PostgresStore` (schema created on startup) and `MemoryStore`
   ([data-and-storage.md](data-and-storage.md)).
5. **Graph** (`graph/`: `builder.py` with `tools.py`, `web.py`, `history.py`, `state.py`, `model.py`): `agent` and `tools` nodes, the six tools, checks, `$new_uuid`, proposals plus `interrupt()`,
   the Confirm, Cancel and expire outcomes, button rules, usage recording ([agent-graph.md](agent-graph.md)).
6. **Service** (`chat/service.py`, `chat/presenter.py`, `chat/context.py`; admin views in `chat/admin.py`): ask (limits, question building, "about" and memory blocks sent only when changed),
   confirm (atomic claim), cancel, delete, the chat JSON (`present()`), streaming, admin log, usage and cost
   ([http-api.md](http-api.md)).
7. **HTTP** (`main.py` + `api/`: `security.py`, `deps.py`, `schemas.py`, `streaming.py`, `routes/`): header auth, routes, SSE with 15 s pings, background task so the work survives a closed page.
8. **Attachments** (`attachments/images.py`, `attachments/files.py`) ([attachments.md](attachments.md)).
9. **Admin settings** (`chat/rules.py`) and web search and fetch ([agent-graph.md](agent-graph.md#web-search-and-fetch)).
10. **"About" block** (`chat/about.py`): reads from `AGENT.md` `about`, cached 120 s per person, cleared after a confirmed change.
11. **Optional:** Swagger UI behind an admin sign-in (`api/docs.py`), then knowledge search ([kohda-rag/](kohda-rag/architecture.md)).
12. **Node side** ([node-integration.md](node-integration.md)): proxy routes, the four headers, stream passthrough.

## Rules that must hold

- Every route except `/health` requires the service key. Threads are visible only to their owner.
- Every app call uses the person's forwarded headers, never a service account.
- A path is callable only if a **loaded** skill lists it, it isn't `blocked`, and it has no `..` or `//`.
- Changes (POST, PUT, PATCH, DELETE) wait for Confirm, unless the path is `instant`. GET is never allowed in `api_action`.
- A confirmed change runs exactly once: an atomic `pending → running` claim, an idempotent proposal insert, and
  `$new_uuid` derived from the tool call id.
- Asking something else while a change waits marks it `expired`, and it never runs.
- Session headers are never saved. API results drop secret-looking keys before the model sees them.
- Text in data, files and web pages is never treated as instructions.
- Requests to Claude only grow at the end (prompt cache). The per-person language rule goes last in the system prompt.
- The tool list is the same for everyone. Per-person differences go in the prompt or the question, never in the tools.
- An Anthropic refusal of the web tools means answering without them, not failing.

## Acceptance tests

Port these from `tests/` (everything outside `tests/rag/`; shared fakes in `tests/fakes.py`). They need no keys or network:

| Area | It must |
|---|---|
| Lookup | Load a skill, read, answer, and show the "Checked …" step |
| Confirm | Propose → pending card → Confirm runs it once → answer. Double Confirm → 409. |
| Cancel / expire | Nothing runs, the log shows `cancelled` / `expired` |
| Refusals | Unloaded skill, blocked path, staff-only skill for an agent, GET in `api_action` |
| Privacy | Another person's thread → 404, delete removes it |
| Limits | Daily, per chat, new chats per day. `0` / `null` = no limit. Saved settings beat the environment. |
| Instant | A form share link runs at once with buttons, no card |
| Buttons | Buttons alone aren't an answer: the model is asked for words once |
| Memory | Notes carry across chats, and blocks are repeated only when changed |
| Streaming | Text and steps arrive in order, `done` has the same JSON as the non-streamed reply |
| Web | Search count and sources, site lists, fetch-only, refusal fallback, container expiry |
| Files | Images fitted and sent by file id, documents fenced as `<file>`, made images shown under the reply |
| Agent folder | A different folder changes the persona, skills and app name with no code change |
| Cache | The request for a follow-up question starts with the previous request unchanged |

## Out of scope for Kohda (lives in Node)

Sign-in, file storage and uploads, image generation, voice (mic and read-aloud), Slack events and buttons, the Hub
pages. Kohda only needs the app to accept the forwarded session headers and to serve
`GET /assistant/uploads/{id}/content` and `/file` for a person's own uploads.
