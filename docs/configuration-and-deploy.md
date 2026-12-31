# Configuration, running and deploying

## Environment (`kohda/.env`, prefix `KOHDA_`)

| Variable | Default | Meaning |
|---|---|---|
| `KOHDA_SERVICE_KEY` | — | Shared with Node. Generate with `openssl rand -hex 32`. Required. |
| `KOHDA_API_URL` | `http://localhost:4000` | The Node backend, without `/api/v1` (`KOHDA_HUB_API_URL` still works) |
| `KOHDA_AGENT_DIR` | `agents/spacematch` | The agent folder, relative to `kohda/` |
| `KOHDA_DATABASE_URL` | empty = in memory | Postgres (Supabase direct or session pooler URL) |
| `KOHDA_ANTHROPIC_API_KEY` | — | Without it, `/ask` answers `503 assistant_off` |
| `KOHDA_MODEL` | `claude-opus-5-5` | The Claude model |
| `KOHDA_EFFORT` | `medium` | `low` · `medium` · `high` |
| `KOHDA_MAX_STEPS` | `100` | Model calls per question, a guard against going in circles. Near it, Kohda answers with what it has |
| `KOHDA_DAILY_LIMIT` | `60` | Questions per person per 24 h (0 = none) * |
| `KOHDA_MAX_QUESTIONS` | `30` | Questions per chat (0 = none) * |
| `KOHDA_WEB_SEARCH`, `KOHDA_WEB_FETCH` | `true` | Web search and page reading * |
| `KOHDA_SANDBOX` | `true` | The sandbox: Claude runs code in an Anthropic container (code execution) and the files it writes are handed to the person, then deleted from Anthropic once the container expires (`graph/sandbox.py`) * |
| `KOHDA_DOCS` | `false` | Swagger UI at `/docs` for admins |
| `KOHDA_GITHUB_TOKEN` | empty | Read-only GitHub token (Contents: Read) for the code tools. Empty = Kohda can't read code |
| `KOHDA_GITHUB_REPOS` | the 3 repos | `name=owner/repo,…`: the only repositories Kohda reads |
| `KOHDA_GITHUB_BRANCH` | `main` | The branch it reads |
| `KOHDA_ENV` | `production` | `development`: DEBUG logs, the step-by-step trace of every request. `production`: INFO. See [Logs](#logs). |
| `KOHDA_LOG_LEVEL` | empty | `DEBUG` · `INFO` · `WARNING` · `ERROR`: overrides the level `KOHDA_ENV` picks |

\* Only until an admin saves the settings page. After that, the saved settings apply.

RAG variables (`RAG_*`, `VOYAGE_API_KEY`) are in `.env.example` and [kohda-rag/environment-setup.md](kohda-rag/environment-setup.md).

## Changes from the Coding desk

The Coding desk (backend `modules/coding`) can change this repo as part of a task. Kohda gets a `desk/<n>` branch and a pull
request only when the task changed it. GitHub runs `.github/workflows/ci.yml` (ruff + pytest). Kohda has no preview:
the task's preview site still talks to the live Kohda. After Approve, the desk merges, calls Render's deploy hook
(`CODING_KOHDA_DEPLOY_HOOK` on the backend; `autoDeploy` stays off here), and marks the task live once `GET /health`
reports a `commit` (Render's `RENDER_GIT_COMMIT`) that includes the merge. Coding tasks may not change `Dockerfile`,
`render.yaml`, `.github/` or `.env` files here.

## Logs

Every line carries the request id (`[7f3a2c]`), also sent back as `X-Request-Id`. If Node sends `X-Request-Id`, Kohda uses that one.

- **Production** (`INFO`): one line in (`→ POST /ask`) and one line out (`← 200 POST /ask  2.3 s`). In between: who asked (id, role,
  channel), new or existing chat, whether knowledge was added, each Claude reply (stop reason, tools, tokens, time), each
  call to the app (method, path, status, time), changes waiting for Confirm, refusals (`refused POST /ask: 429 daily_limit`)
  and errors. No question text, emails, cookies or keys.
- **Development** (`KOHDA_ENV=development`): also every `@traced` function (`core/trace.py`) as it starts and ends: file and line
  (`chat/service.py:207`), what it does, each parameter with its type, a short value and what it means, then what it returned
  and how long it took. Nested calls are indented, so a request reads top to bottom. Secrets, cookies and emails show as `***`.

To trace another function, put `@traced` on it (`@traced(what="…", name="what this parameter means")` to describe it).

## Admin settings (no deploy needed)

Admin panel › Kohda › Settings saves one `Rules` row (`chat/rules.py`), applied from the next question:

| Field | Meaning |
|---|---|
| `limitsOn` | Off = no limits at all |
| `messagesPerDay`, `chatsPerDay`, `messagesPerChat` | Per person. `null` = no limit. |
| `webSearch`, `searchesPerQuestion` (1–10), `searchesPerDay` | Web search |
| `webFetch`, `fetchesPerQuestion` (1–10) | Reading whole pages |
| `sitesMode` (`any` · `only` · `block`), `sites` (up to 100 domains) | Which sites search and fetch may use |

Web search also has to be allowed in the Claude Console (Settings › Capabilities).

## Run locally

```bash
cd kohda
cp .env.example .env      # fill in the values
uv sync
uv run kohda              # http://localhost:8000
```
In `backend/.env`, set `KOHDA_URL=http://localhost:8000` and the same `KOHDA_SERVICE_KEY`, then restart the backend.

## Tests

```bash
uv run pytest -q
```
The tests use a scripted model (`Script` in `tests/fakes.py`) and a fake app API, so they need no keys and no
network. They cover lookups, Confirm, Cancel and expiry, refusals, private threads, limits, memory, streaming, web
search and fetch, images, documents, settings and languages. The RAG database tests need an isolated Postgres with
pgvector (`RAG_TEST_DATABASE_URL`) and are skipped without it.

## Deploy (Render)

- `kohda/Dockerfile`: Python 3.12 slim + `uv`. It installs locked dependencies, copies `src/` and `agents/`, and runs
  `uvicorn kohda.main:app` on `$PORT` (default 8000).
- `kohda/render.yaml`: a Docker web service, health check `/health`, auto-deploy off. Fill in the secrets in Render.
- After deploying, set `KOHDA_URL` (the Render URL) and `KOHDA_SERVICE_KEY` on the Node backend.
- The free plan sleeps when idle, so the first question after a sleep waits about 30–60 seconds.
- Editing the agent folder needs a redeploy, because the files are baked into the image.

## When something is wrong

| Symptom | Check |
|---|---|
| Hub says "Kohda refused the backend" | `KOHDA_SERVICE_KEY` differs between Node and Kohda |
| "Kohda isn't reachable" | `KOHDA_URL`, or the Render service is asleep or down |
| `assistant_key` / `assistant_credit` | Anthropic key rejected, or the account is out of credit |
| Kohda won't start | A broken `AGENT.md` or skill file. The log names the file. |
| Answers never use the web | Admin settings, and the Claude Console's capabilities |
| Chats vanish after a restart | `KOHDA_DATABASE_URL` is empty |
