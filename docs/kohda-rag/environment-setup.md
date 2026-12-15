# Environment setup

All settings are read by `kohda.rag.config.RagSettings` (prefix `RAG_`, same `kohda/.env` file as the rest of Kohda).
`kohda/.env.example` lists every one, commented out with its default. `kohda-rag status` and the admin Knowledge page
show configuration problems (`RagSettings.problems()`); secrets are never printed.

## Minimum to try it locally

1. A Postgres with pgvector. For an isolated test database:
   `docker run -d --name kohda-rag-test-db -e POSTGRES_PASSWORD=... -p 5434:5432 pgvector/pgvector:pg17`
2. In `kohda/.env`: `VOYAGE_API_KEY=...`, `RAG_ENABLED=true` (and `KOHDA_DATABASE_URL` pointing at that database).
3. `uv run kohda-rag migrate --dry-run`, then `uv run kohda-rag migrate`.
4. `uv run kohda-rag sync skills` (indexes the skill files and the AGENT.md "Hub pages" section).

## Variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `RAG_ENABLED` | `false` | Master switch. Off = Kohda behaves exactly as before. |
| `VOYAGE_API_KEY` | — | Voyage AI key. Without a payment method Voyage limits the account to 3 requests/min and 10K tokens/min. |
| `RAG_EMBEDDING_PROVIDER` | `voyage` | Only Voyage is implemented. |
| `RAG_EMBEDDING_MODEL` | `voyage-4` | |
| `RAG_EMBEDDING_DIMENSIONS` | `1024` | Must match the migrated column (256, 512, 1024, 2048 for voyage-4). |
| `RAG_EMBEDDING_BATCH_SIZE` | `32` | Texts per Voyage request (also capped by token count). |
| `RAG_EMBEDDING_CONCURRENCY` | `2` | Parallel Voyage requests. |
| `RAG_EMBEDDING_TIMEOUT_SECONDS` | `30` | |
| `RAG_EMBEDDING_MAX_RETRIES` | `5` | Background indexing only; searches never retry. |
| `RAG_DATABASE_SCHEMA` | `ai` | |
| `RAG_ORGANIZATION_ID` | `spacematch` | The Hub is one organization today; every row carries it. |
| `RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP` | `600` / `80` | Tokens (estimated as characters / 4). |
| `RAG_VECTOR_TOP_K` / `RAG_KEYWORD_TOP_K` | `20` / `20` | Candidates per list before fusion. |
| `RAG_FINAL_TOP_K` | `8` | Chunks given to the model at most. |
| `RAG_MAX_CONTEXT_TOKENS` | `6000` | Budget for retrieved text per search. |
| `RAG_MIN_SIMILARITY` | `0.35` | Cosine similarity below which a vector-only match is dropped. |
| `RAG_MAX_CHUNKS_PER_DOCUMENT` | `3` | Diversity cap. |
| `RAG_RRF_K` | `60` | Reciprocal Rank Fusion constant. |
| `RAG_RERANK_ENABLED` / `RAG_RERANK_MODEL` | `false` / `rerank-2.5` | Voyage reranker (billed). |
| `RAG_AUTO_INDEX_ENABLED` | `false` | Background worker syncs allowlisted sources every `RAG_SYNC_INTERVAL_MINUTES` (30). |
| `RAG_MEMORY_ENABLED` | `false` | Use `ai.memories` instead of `kohda.memories`. |
| `RAG_MEMORY_TOP_K` / `RAG_MEMORY_RETENTION_DAYS` | `5` / `0` | 0 = keep until forgotten. |
| `RAG_TECHNICAL_INDEX_ENABLED` | `false` | Index allowlisted source code (admins only). |
| `RAG_TECHNICAL_PATHS` | kohda/backend/frontend module paths | Comma separated, relative to the monorepo root. |
| `RAG_DOCS_PATHS` | empty | Extra folders of `.md`, `.txt`, `.pdf` to index. |
| `RAG_MAX_RETRIEVAL_ITERATIONS` | `3` | Knowledge tool calls per question. |
| `RAG_RETRIEVAL_TIMEOUT_MS` | `5000` | Per search list. |
| `RAG_AUTO_RETRIEVE` | `true` | Look up before answering when the question needs knowledge. |
| `RAG_PROMPT_MODE` | `full` | `lean` leaves AGENT.md `rag_sections` out of the prompt. |
| `RAG_SUMMARIES_ENABLED` | `false` | Summarize long chats (Anthropic call, billed). |
| `RAG_SUMMARY_TRIGGER_TOKENS` / `RAG_SUMMARY_KEEP_TURNS` / `RAG_SUMMARY_MODEL` | `40000` / `6` / `claude-haiku-5-5` | |
| `RAG_LOG_RETRIEVAL` / `RAG_TRACK_USAGE` / `RAG_DEBUG` | `true` / `true` / `false` | Debug adds score breakdowns to the admin playground. |

Backend: no new variables. The Node backend sends `X-Kohda-Channel` and proxies `/api/v1/assistant/admin/rag/*`
(admins only) and `/api/v1/assistant/memories`, `/feedback`. Uploads through the admin page are capped at 8 MB.
