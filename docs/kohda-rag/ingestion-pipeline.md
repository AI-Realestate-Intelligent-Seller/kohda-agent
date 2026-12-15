# Ingestion pipeline

`kohda.rag.indexing.Indexer` turns allowlisted sources into versioned, embedded chunks.

## Sources (explicit allowlist)

Only the sources below exist (`sources.BUILTIN`). Nothing else in the database, repository or chat history is sent
to Voyage.

| Knowledge base | Source type | What | Visibility |
| --- | --- | --- | --- |
| `hub-help` | `skills` | Skill bodies from `agents/spacematch/skills/*.md` and the AGENT.md sections in `rag_sections` | org; `staff_only` skills → staff |
| `hub-docs` | `docs` | `.md`, `.txt`, `.pdf` under `RAG_DOCS_PATHS` (empty by default) | org |
| `listings` | `hub_listing_events` | Listing feedback / showing notes (`listing_events`) | restricted to whoever may see the listing |
| `cma` | `hub_cma` | Published CMA report summaries (`cma_reports`) | restricted to the listing |
| `marketing` | `hub_listing_plans`, `hub_email_templates` | Finished listing plans; team email templates (status `team` only) | listing plans restricted; templates org |
| `technical` | `code` | Files under `RAG_TECHNICAL_PATHS`, only when `RAG_TECHNICAL_INDEX_ENABLED=true` | technical (admins) |
| `uploads` | `upload` | Files an admin uploads on the Knowledge page | chosen at upload (org / staff / admin) |

Code indexing excludes `.env*`, keys and certificates, credentials files, `node_modules`, `dist`, `build`, `.venv`,
lock files, binaries and images; lines that look like secrets (`api_key = ...`, `sk-...`, bearer tokens, private key
blocks) are replaced by `[redacted]` before chunking, and each file records its repository's git revision.

## Steps for one document

1. **Extract** text (Markdown as-is; PDF via `pypdf`; Hub records rendered to readable text).
2. **Normalize**: line endings, whitespace, Markdown noise.
3. **Hash** the text. Unchanged hash + same `index_config` → skipped (only access metadata is refreshed).
4. **Chunk**: Markdown by heading path ("Listings › CMA"), code at top-level declarations, packed to
   `RAG_CHUNK_SIZE` with `RAG_CHUNK_OVERLAP`.
5. **Contextual header** per chunk (document, type, module, section, property address, MLS #, report version, file @
   revision, date, page). The header is embedded and keyword-indexed; `content` keeps the original words as evidence.
6. **Embed** new chunk texts with Voyage (`input_type=document`). A chunk whose `contextual_content` hash and model
   already exist reuses that embedding (no tokens spent).
7. **Publish** atomically as a new version (see database-schema.md). Failure → document `failed`, old version stays.

## Sync

- `kohda-rag sync <type|all>` runs now (`--dry-run` counts without writing or calling Voyage; `--full` ignores the
  cursor; `--queue` hands it to the running service).
- Hub connectors are incremental by `updated_at` cursor. Records that disappear (or stop qualifying, e.g. a template no
  longer `team`) are retired (`deleted`) on the next sync; `reconcile` does a full check.
- Jobs live in `ai.sync_jobs`; the in-process worker claims them with `SKIP LOCKED`, requeues stale `running` jobs,
  and with `RAG_AUTO_INDEX_ENABLED=true` schedules a sync of every active source every `RAG_SYNC_INTERVAL_MINUTES`.
- `POST /rag/events` (staff) queues a sync of the source for an entity type. **Not wired yet**: the backend does not
  call it on listing/CMA changes, so freshness depends on the scheduled sync. Access changes and deletions are still
  enforced at once, because listing access is checked live at query time.

## Cost

voyage-4 is listed at $0.06 per million tokens (first 200M free per account). Indexing the eval fixture set (115
chunks) used 17,485 tokens. Usage per job is stored in `sync_jobs.embedding_tokens`.
