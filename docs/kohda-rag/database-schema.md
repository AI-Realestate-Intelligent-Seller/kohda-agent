# Database schema

Migration: `src/kohda/rag/migrations/0001_ai_schema.sql` (rollback: `0001_ai_schema.down.sql`). It is applied only by
`uv run kohda-rag migrate`, never at startup. It is additive: a new schema `ai` (name from `RAG_DATABASE_SCHEMA`),
plus three counters on `kohda.usage`. No existing Hub or Kohda table is dropped, renamed or rewritten.

The templates `{schema}`, `{vs}` (the schema pgvector is installed in, `public` on Supabase today) and `{dims}`
(`RAG_EMBEDDING_DIMENSIONS`) are filled in at apply time. Every table has row level security enabled with **no
policies**, so Supabase's `anon` / `authenticated` roles can never read them; Kohda connects as the owner and filters
every query itself.

| Table | Purpose | Notes |
| --- | --- | --- |
| `knowledge_bases` | Groups of sources (`hub-help`, `listings`, `technical`, ...) | `configuration.roles` limits a whole base (technical = `["admin"]`) |
| `sources` | One allowlisted source (skills, docs, code, a Hub table connector, uploads) | status, last sync, last error, cursor in jobs |
| `documents` | One logical document | unique `(organization_id, source_id, source_identifier)`: re-ingesting updates, never duplicates; `version` / `active_version`; `visibility` org, staff, admin, restricted, technical; `entity_type/entity_id` for listing-scoped knowledge; `index_config` records model + chunk settings |
| `document_chunks` | Searchable pieces | `content` (evidence) + `contextual_content` (with header, embedded); `embedding vector(1024)` (nullable: keyword search still works); generated `search_vector` tsvector; HNSW cosine + GIN indexes |
| `document_permissions` | Extra access for `restricted` documents | principal `user`, `email`, `role`, or `listing` (= whoever may see that listing, checked live) |
| `memories` | Long-term per-person notes | unique hash per person; embedding for relevance; `expires_at`; soft delete |
| `conversation_summaries` | Summary of the start of a long chat | which messages it replaces, model and tokens |
| `retrieval_logs` | Observability | `query_hash` only (no question text), chunk ids, scores, latency, tokens, errors |
| `sync_jobs` | Indexing queue | dedupes pending jobs; `FOR UPDATE SKIP LOCKED` claim; counts; `dry_run`; retries |
| `feedback` | Thumbs up / down on answers | |
| `schema_migrations` | Applied RAG migrations | |
| `kohda.usage` (+3 columns) | `embedding_tokens`, `rerank_tokens`, `retrievals` | added with `add column if not exists`; Kohda only writes them when non-zero, so it still runs before the migration |

## Versioning

`RagStore.publish()` runs in one transaction with the document row locked: insert the new version's chunks, flip
`active_version`, delete the previous version's chunks, reset permissions. Searches always read `active_version`, so a
reader never sees half of a document. If embedding fails, the document is marked `failed` with the error and the
previously indexed version stays searchable.

## Changing embedding dimensions

The column type is `vector(1024)`. To change `RAG_EMBEDDING_DIMENSIONS` you need a new migration that adds a new
column (or recreates the index) and then `uv run kohda-rag rebuild-embeddings`. `kohda-rag status` reports a mismatch
between the configured and stored dimensions, and Kohda refuses semantic search rather than mixing sizes.
