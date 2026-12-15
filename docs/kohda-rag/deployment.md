# Deployment

RAG ships turned off. Deploying the code changes nothing until the steps below are done, in this order. Each step can
be stopped at, and each is reversible.

## 0. Before you start

- Kohda (Render), the backend and the frontend are deployed from their own repositories as before; deploy all three
  (the backend adds `X-Kohda-Channel`, the admin proxy and Slack references; the frontend adds the Knowledge page and
  chat references). Old and new versions work with each other: Kohda treats a missing channel as `web`.
- Voyage: add a payment method in the Voyage dashboard before indexing anything sizeable. Without one the account is
  limited to 3 requests/min and 10K tokens/min (searches will mostly fall back to keyword-only). voyage-4 is
  $0.06 per million tokens after the free 200M.
- Supabase already has pgvector 0.8.2 in `public`. Take a backup (or confirm point-in-time recovery) before step 1.

## 1. Create the schema

From `kohda/`, with `KOHDA_DATABASE_URL` pointing at the target database (direct or session-pooler URL):

```bash
uv run kohda-rag migrate --dry-run     # prints "Would apply 0001 ..." and changes nothing
uv run kohda-rag migrate               # creates schema ai + 3 columns on kohda.usage (additive)
uv run kohda-rag status                # migrations, configuration problems, counts
```

Rollback (drops schema `ai` and the three `kohda.usage` columns; nothing else):

```bash
uv run kohda-rag rollback 0001 --yes
```

## 2. Configure Kohda (Render environment)

```
VOYAGE_API_KEY=...            # secret
RAG_ENABLED=true
```

Leave `RAG_AUTO_INDEX_ENABLED`, `RAG_MEMORY_ENABLED`, `RAG_TECHNICAL_INDEX_ENABLED`, `RAG_SUMMARIES_ENABLED` and
`RAG_RERANK_ENABLED` off for the first rollout. Restart. The logs say `RAG on: schema ai, ...` or `RAG off: <reason>` (a missing migration
or a dimension mismatch disables RAG; Kohda keeps answering).

## 3. Index, smallest first

```bash
uv run kohda-rag sync skills --dry-run   # what would be indexed, no Voyage calls
uv run kohda-rag sync skills
uv run kohda-rag search "how do I request a CMA" --email someone@example.com --role agent
```

Then, after checking results in Admin panel › Team › Knowledge › Search playground:

```bash
uv run kohda-rag sync hub_email_templates
uv run kohda-rag sync hub_cma
uv run kohda-rag sync hub_listing_events
uv run kohda-rag sync hub_listing_plans
```

These contain listing data: they are sent to Voyage for embedding. Each sync is resumable (cursor) and idempotent.

## 4. Optional features, one at a time

| Feature | Steps |
| --- | --- |
| Scheduled sync | `RAG_AUTO_INDEX_ENABLED=true` (every `RAG_SYNC_INTERVAL_MINUTES`) |
| Long-term memory | `uv run kohda-rag import-memories`, then `RAG_MEMORY_ENABLED=true` |
| Lean prompt | `RAG_PROMPT_MODE=lean` after skills are indexed |
| Code knowledge (admins, Coding desk) | `RAG_TECHNICAL_INDEX_ENABLED=true`, review `RAG_TECHNICAL_PATHS`, `uv run kohda-rag sync code --dry-run`, then `sync code`. Render's checkout must contain those paths. |
| Summaries | `RAG_SUMMARIES_ENABLED=true` (extra Anthropic calls) |
| Rerank | `RAG_RERANK_ENABLED=true` (extra Voyage calls) |

## Turning it off

`RAG_ENABLED=false` and restart: every RAG code path is skipped; the `ai` schema can stay. Rollback (step 1) removes
it entirely.
