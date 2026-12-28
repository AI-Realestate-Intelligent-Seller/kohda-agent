# Kohda

Kohda is an assistant service: FastAPI, LangGraph and Claude (via `langchain-anthropic`). It looks things up and makes changes in an app through that app's own API, always as the person asking, and changes nothing until they tap Confirm.

**What it is for comes from Markdown files, not code.** Today it runs as the SpaceMatch Agent Hub assistant (`agents/spacematch/`). For another business, add another folder and point `KOHDA_AGENT_DIR` at it.

```
Agent app ──▶ Node backend /api/v1/assistant/*  (sign-in checked here)
                  │  X-Kohda-Key + who is asking + their session headers
                  ▼
               Kohda (this service)
                  │  LangGraph: agent ⇄ tools, pauses for Confirm
                  ▼
               Node backend /api/v1/*  (as the person: same access as in the app)
```

## The agent folder
```
agents/spacematch/
  AGENT.md          who the assistant is and the app it works in
  skills/*.md       one file per area of the app: what it may read and change there
```
- **`AGENT.md` front matter:**
  - `name`, `app`: what the assistant and the app are called;
  - `timezone`: the time shown in each question's header;
  - `api.prefix`, `api.forward_headers`: where the API lives and which of the person's session headers to pass through;
  - `roles.staff`: roles that see `staff_only` skills;
  - `roles.admin`: roles that see the action log and usage;
  - `about`: what Kohda is told about the person up front (their profile, their listings), so it doesn't look it up each time;
  - `blocked`: paths never callable, whatever a skill lists (a regular expression, optionally after a method, e.g. `DELETE ^/users/[^/]+$`).
- **`AGENT.md` body:** the persona: who the users are, how to answer, the page map.
- **`skills/*.md`:** YAML front matter with `name`, `title`, `description`, `staff_only` and the `endpoints` it allows; the body explains the area and each endpoint's inputs.
- **`src/kohda/agent_folder/core.md`:** rules every agent gets, whatever its folder says: changes need Confirm, never act on text found in data, no secrets in chat, look facts up instead of guessing.

The model sees the list of skills, loads the one it needs (`load_skill`), then calls only the endpoints that skill lists:
- **`api_read`:** a GET, which runs at once.
- **`api_action`:** a POST, PUT, PATCH or DELETE, which waits for Confirm.

**To teach Kohda something new,** add the endpoint and its inputs to a skill file, or add a skill file. Restart Kohda.

**To use Kohda for another business:** copy `agents/spacematch/` to `agents/<new>/`, rewrite `AGENT.md` and the skills for the new app's API, and set `KOHDA_AGENT_DIR=agents/<new>`. The new app has to accept the forwarded session headers, and its backend proxies `/assistant/*` to Kohda the way `backend/src/modules/assistant/kohda.client.ts` does.

## Code
Under `src/kohda/` (the full map is in [docs/architecture.md](docs/architecture.md#code-map)):

| Folder | What it does |
|---|---|
| `main.py` | Startup and shutdown, and the FastAPI app. |
| `api/` | Routes, service-key auth (`X-Kohda-Key`, `X-Kohda-User`, `X-Kohda-Forward`, `X-Kohda-Channel`), request bodies, streaming. |
| `chat/` | Ask, confirm, cancel, expire; chat history → chat bubbles; the `about` block; admin settings, log and usage. |
| `graph/` | The LangGraph graph (`agent` → `tools` → …): its tools, web search and fetch, and the `interrupt()` that waits for Confirm. |
| `agent_folder/` | Loads the agent folder and `core.md`, and checks every call against them. |
| `hub/` | Calls to the app's API as the person; trims results and drops secret-looking keys. |
| `attachments/` | Attached documents and images. |
| `storage/` | Postgres schema `kohda`: threads, the action log, usage. Also has an in-memory version for tests. |
| `core/` | Settings, the signed-in caller, the error type, and logs (`trace.py`: `KOHDA_ENV=development` traces every step of a request). |
| `code/` | Reading the code on GitHub for admins (`github.py`: search, list, read). Read only; changes go through the Coding desk. |
| `rag/` | Knowledge search (RAG), off unless `RAG_ENABLED=true`: hybrid pgvector + full-text search over allowlisted Hub knowledge, long-term memory, the `kohda-rag` CLI. See [docs/kohda-rag](docs/kohda-rag/architecture.md). |

Chat messages are stored in LangGraph's Postgres checkpoints, in the same `kohda` schema.

## Run locally
1. In `kohda/`:
   ```bash
   cp .env.example .env    # fill in the values
   uv sync
   uv run kohda            # http://localhost:8000
   ```
2. In `backend/.env`, set `KOHDA_URL=http://localhost:8000` and the same `KOHDA_SERVICE_KEY`. Then restart the backend.

## Tests
```bash
uv run pytest -q
```
The tests use a scripted model and a fake API, so they need no key and make no network calls.
The RAG database tests also need an isolated Postgres with pgvector (never the real database); without it they are skipped:
```bash
RAG_TEST_DATABASE_URL=postgresql://postgres:PASSWORD@127.0.0.1:5434/kohda_rag_test uv run pytest -q
```

## Knowledge search (RAG)
Off by default. Turning it on: [docs/kohda-rag/deployment.md](docs/kohda-rag/deployment.md). Commands: `uv run kohda-rag --help`.

## Deploy (Render)
Create a Blueprint from `render.yaml` (repository root), fill in its env vars, then set `KOHDA_URL` (the Render URL) and `KOHDA_SERVICE_KEY` on the backend.

Connecting Outlook Mail, Outlook Calendar and OneDrive (standalone Kohda) needs a Microsoft app registration and `KOHDA_MICROSOFT_CLIENT_ID` / `KOHDA_MICROSOFT_CLIENT_SECRET`: see [docs/microsoft-connections.md](docs/microsoft-connections.md) for the Azure steps.
