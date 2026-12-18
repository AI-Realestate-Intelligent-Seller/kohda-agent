# Data and storage

Kohda uses one Postgres database (`KOHDA_DATABASE_URL`, the Hub's Supabase works) and keeps everything in its own
schema, `kohda`. It never touches the Hub's tables directly. `storage/store.py` creates the tables on startup
(`create … if not exists`), so there are no migration files for the core tables. RAG adds schema `ai`
([kohda-rag/database-schema.md](kohda-rag/database-schema.md)).

Connection: a `psycopg` async pool, max 10 connections, autocommit, no prepared statements (so it works through
Supabase's pooler), `search_path=kohda,public`.

## Tables

| Table | One row per | Key columns |
|---|---|---|
| `kohda.threads` | Chat | `id`, `user_id`, `user_name`, `user_email`, `title`, `created_at`, `updated_at` |
| `kohda.actions` | Proposed change | `thread_id`, `tool_call_id` (unique), user, `skill`, `method`, `path`, `body` (jsonb), `summary`, `status`, `result`, `created_at`, `decided_at` |
| `kohda.usage` | Model call or question | `thread_id`, user, `model`, `asked` (1 for a question, 0 for a model call), `input_tokens`, `output_tokens`, `cache_read`, `cache_write`, `searches` (+ RAG counters) |
| `kohda.memories` | Note about a person | `id` (`n` + 7 hex), `user_id`, `note`, `created_at` |
| `kohda.settings` | Exactly one row (`id = 1`) | `data` (jsonb `Rules`), `updated_by`, `updated_at` |

Action `status`: `pending → running → done | failed`, or `pending → cancelled | expired`. The action log keeps its rows
when a chat is deleted.

## Chat messages: LangGraph checkpoints

The messages themselves are stored by `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) in its own tables in the
same schema, keyed by the thread id. `kohda.threads` is the list and the ownership check. The checkpoint holds the
graph state (`messages`, `skills`, `halt`) and any interrupt waiting for Confirm.

Extra data rides on each question message (`additional_kwargs`): `attachments` (for the chat bubble), `fileIds`
(Anthropic files to delete later) and `ragSources`. The message id `q<epoch-ms>-<hex>` gives the bubble its time.

## Memory between chats

Without RAG memory, each question may carry a `[Your memory: …]` block with:
- the person's notes (`kohda.memories`, up to 60), and
- the titles of their 8 most recent other chats.

It is sent again only when it changed since it was last sent in that chat. With `RAG_MEMORY_ENABLED=true`, notes live in
`ai.memories` instead, and only notes related to the question are sent. In a Slack channel, no notes are used at all
([kohda-rag/memory-management.md](kohda-rag/memory-management.md)).

## Limits are counted from usage

| Limit | Counted as |
|---|---|
| Questions per day | Sum of `asked` in the last 24 hours |
| New chats per day | Threads whose first usage row is in the last 24 hours (deleting a chat doesn't give one back) |
| Searches per day | Sum of `searches` in the last 24 hours |
| Questions per chat | Human messages in the thread's checkpoint |

## Cost estimate (admin usage page)

`service.RATES` holds USD per million tokens (input, output, cache read, cache write) per model, plus $0.01 per web
search and Voyage prices for RAG. It's an estimate for the admin page only, so update the table when prices or models change.

## In-memory store

`MemoryStore` + LangGraph's `InMemorySaver` behave the same, without a database. They are used by the tests and when
`KOHDA_DATABASE_URL` is empty.
