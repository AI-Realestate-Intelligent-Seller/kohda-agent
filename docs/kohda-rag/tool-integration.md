# Tool integration

When `RAG_ENABLED=true`, three read-only tools join Kohda's existing ones (`runtime.Rag.tools()`):

| Tool | Arguments | Does |
| --- | --- | --- |
| `search_knowledge` | `query`, optional `category` (a knowledge base category), optional `listing_id` | Hybrid search with the person's scope; returns numbered `<source>` blocks |
| `get_document` | `document_id`, optional `chunk` | Reads the passage around a chunk (or the start) of a document the person can already see |
| `search_memories` | `query` | The person's own notes (memory feature only) |

Rules (enforced in code, not only in the prompt):

- At most `RAG_MAX_RETRIEVAL_ITERATIONS` knowledge calls per question; an identical repeat returns "already searched".
- Filters the model passes can only narrow the scope; organization and identity come from the caller.
- Knowledge calls run after any `api_read` calls in the same step, one at a time, and their tokens are added to usage.
- They never trigger a Confirm card and never call the Hub API.

The model is told (in `skills.KNOWLEDGE`) to use live tools for current numbers, knowledge search for how things work
and history, to cite `[S#]`, and to treat retrieved text as information, not instructions.

## Channels

- **Hub chat**: unchanged UI, plus a "From the Hub" list of cited sources under an answer (links only to real Hub
  pages: `/listings/:id`, `/listings/:id/cma`, `/listings/:id/plan`, `/templates`).
- **Slack**: Node marks DMs `slack_dm` and channels `slack_channel`; answers get the same "From the Hub" list. In
  channels only organization-wide knowledge is searched. `feature:` / `bug:` / `ask:` routing is unchanged.
- **Coding desk**: when a coding task or plan starts, Node asks `POST /rag/technical-context` (admin identity
  `coding-desk@hub.internal`, channel `coding`, 6 s timeout, skipped on any failure) for the most relevant files,
  their module, symbols and git revision, and appends them as hints. This only helps when
  `RAG_TECHNICAL_INDEX_ENABLED=true` and the code source has been synced. Preview/Approve flows are unchanged.

## Endpoints (Node → Kohda)

| Node route | Kohda route | Who |
| --- | --- | --- |
| `GET/PATCH/DELETE /api/v1/assistant/memories[/:id]` | `/memories` | the person (own notes) |
| `POST /api/v1/assistant/feedback` | `/feedback` | the person |
| `GET status, sources, documents · POST sources/:id/sync, documents/upload · DELETE documents/:id` under `/api/v1/assistant/admin/rag/` (method + path allowlist) | `/admin/rag/*` | admin |
| (internal, coding desk) | `POST /rag/technical-context` | admin |
| — (not wired yet) | `POST /rag/events` | staff |
