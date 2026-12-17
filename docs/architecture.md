# Architecture

## The parts

```
Hub chat (browser) ─┐
Slack (bot)  ───────┼─► Node backend  /api/v1/assistant/*      signs the person in
Coding desk  ───────┘        │  X-Kohda-Key, X-Kohda-User, X-Kohda-Forward, X-Kohda-Channel
                             ▼
                      Kohda (FastAPI)                           kohda/src/kohda/
                             │  LangGraph: agent ⇄ tools, pauses for Confirm
                             ├─► Claude (Anthropic API)         the model, plus web search / fetch
                             ├─► Node backend /api/v1/*         lookups and changes, as the person
                             └─► Postgres, schema `kohda`       chats, action log, usage, settings
```

- **Node** is the only door. Browsers and Slack never reach Kohda directly.
- **Kohda** decides what to say and do. It holds no Hub data of its own: every fact comes from a live API call made
  with the person's own session, so it sees exactly what they could see in the app.
- **What Kohda is for comes from Markdown**, not code: `agents/spacematch/AGENT.md` and `skills/*.md`
  ([agent-folder.md](agent-folder.md)). The Python code is the same for any business.

## Code map

| File | Job |
|---|---|
| `main.py` | FastAPI app, startup (DB pool, checkpointer), header auth, routes, streaming |
| `service.py` | Ask, confirm, cancel, delete; limits; builds each question; turns history into chat bubbles; admin log and usage |
| `agent.py` | The LangGraph graph, the tool definitions, tool checks, `interrupt()` for Confirm, web tools |
| `skills.py` | Loads the agent folder and `core.md`, checks each API call, builds the system prompt |
| `api.py` | HTTP calls to the app as the person; trims results and drops secret-looking keys |
| `about.py` | The "what the app has on this person" block (profile, listings), cached 2 minutes |
| `files.py`, `images.py` | Attached documents (text extracted) and images (sent to Claude) |
| `rules.py` | Admin settings (limits, web search and fetch, site lists) |
| `store.py` | Postgres tables, plus an in-memory version for tests |
| `docs.py` | Optional Swagger UI at `/docs`, admins only |
| `core.md` | Rules every agent gets, whatever its folder says |
| `rag/` | Knowledge search, off by default ([kohda-rag/](kohda-rag/architecture.md)) |

## One question, step by step

1. The person types in the Hub chat. The page calls `POST /api/v1/assistant/ask` on Node.
2. Node checks their sign-in, then calls Kohda's `POST /ask` with the service key, who they are, their session headers
   and the channel (`web`, `slack_dm`, `slack_channel` or `coding`).
3. Kohda checks the key, the daily and per-chat limits, and creates the thread if it's new.
4. It builds the question: a header line (time, name, role, email), the "about" block, memory notes, attached files
   and images, then the person's words. Blocks that haven't changed since they were last said in this chat are left out.
5. The graph runs. Claude loads the skills it needs, reads with `api_read` (runs at once), and proposes changes with
   `api_action` (waits). Each read is a real call to Node as the person.
6. If a change is proposed, the graph pauses (`interrupt`). The chat shows a Confirm card.
7. **Confirm** → Node → Kohda `POST /threads/{id}/confirm`. The change runs as the person, Claude reads the result,
   and the answer goes on. **Cancel**, or asking something else instead, means nothing happens.
8. The answer streams back as server-sent events, with steps such as "Checked Listings" as they happen.

## Where state lives

| What | Where |
|---|---|
| Chat messages and graph state | LangGraph checkpoints in Postgres (schema `kohda`) |
| Thread list, action log, usage, notes, settings | Tables in schema `kohda` ([data-and-storage.md](data-and-storage.md)) |
| Images shown to Claude | Anthropic Files API, deleted with the chat |
| The person's session headers | Only in memory for one request (`Ctx`), never saved |
| Attached files themselves | Node's storage (`chat-uploads/<userId>/…`). Kohda fetches them as the person. |

Without `KOHDA_DATABASE_URL`, everything is kept in memory and lost on restart (only for development and tests).
