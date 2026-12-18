# Testing and evaluation

## Automated tests

```bash
cd kohda
uv run pytest -q                                   # RAG database tests are skipped without a test database
RAG_TEST_DATABASE_URL=postgresql://postgres:PASSWORD@127.0.0.1:5434/kohda_rag_test uv run pytest -q
```

`RAG_TEST_DATABASE_URL` must be an **isolated** Postgres with pgvector (e.g. the `pgvector/pgvector:pg17` Docker
image); the tests truncate the `ai` tables and minimal copies of the Hub tables in it. They use a deterministic
hash embedder and a mocked Voyage HTTP API, so they need no key and make no network calls.

Last run (2026-12-15, local Docker pgvector 0.8 / Postgres 17): **89 passed** (41 existing Kohda tests + 48 RAG
tests). Lint: `uvx ruff check src/kohda/rag tests/rag` passes. The RAG tests (`tests/rag/`, shared setup in `tests/rag_support.py`) cover:

| Area | Tests |
| --- | --- |
| Chunking | Markdown sections and overlap, code split at declarations, contextual header (property, MLS, version), normalization |
| Routing | greetings / live questions / knowledge questions; identifier extraction |
| Config and safety | validation problems; secret redaction and excluded paths (`.env`, `node_modules`, `dist`) |
| Voyage client (mocked) | batching and `input_type`; wrong dimensions rejected; 429 retried with a ≥ 20 s wait (stubbed), 401 not retried and the key never in errors; searches fail fast and the breaker skips Voyage for 60 s |
| Indexing | idempotent re-ingest and embedding reuse; atomic version replace; failed embedding keeps the previous version; concurrent indexing of one document; Hub source sync with deletions; dry run changes nothing |
| Retrieval | hybrid semantic + keyword + exact; filters and token budget; irrelevant results not injected; Voyage down → keyword fallback |
| Access | listing knowledge follows Hub access live (owner, other agent, pending vs active broker, reassignment, deletion); `get_document` and neighbours access-checked; organization isolation; technical knowledge admin-only and never in channels; shared Slack channel gets no private knowledge; knowledge base switch and roles; same query from two people never shares results |
| Memory | per-person isolation, dedupe, refusal of secrets; HTTP routes per person (another person can't edit/delete); legacy import once, old table untouched |
| Tools and chat | tool iteration bound, duplicates, source numbering; injected instructions stay fenced data; chat uses knowledge and keeps the Confirm card; greeting does no retrieval; RAG off changes nothing; channel header only trusted from Node |
| Admin routes | agents and ops get 403; upload (Markdown), fake PDF and bad file types rejected; staff-only upload not visible in a Slack channel or to an agent; document detail, status, delete |

Backend: `npx tsc --noEmit` passes; `npm run test:coding` 10 pass. Frontend: `tsc -b` and `vite build` pass; Biome
lint reports nothing new in the changed files.

**Not covered by automated tests**: conversation summaries (`memory/summarize.py`, needs an Anthropic call), Voyage rerank,
PDF text extraction of a real PDF, the background worker's schedule, `/rag/technical-context` over HTTP, the Slack
"From the Hub" block and the Knowledge page in a browser.

## Retrieval evaluation

```bash
uv run kohda-rag --database-url <isolated test db> eval [--json] [--keep] [--pace 21]
```

`rag/evaluation/queries.yaml` holds 21 scenarios run against fixture data in a separate organization (`kohda-eval`, people
Ann and Bob = agents, Dee = admin): how-to questions, CMA and feedback history, live-data questions that must not
retrieve, a marketing plan, technical questions (admin vs agent), another agent's listing (must not leak), an
irrelevant question (must return nothing), an injected instruction (must stay fenced), and greetings.

Metrics: routing accuracy (retrieve / live / none as expected), recall@K (expected documents found), precision
(share of returned chunks from expected documents), unauthorized exposures (forbidden documents returned), empty
correctness, latency, context tokens.

### Measured: 2026-12-15, real Voyage `voyage-4` (1024 dims), local Postgres

| Metric | Value |
| --- | --- |
| Queries | 21 (18 with semantic search; 3 fell back to keyword-only on a Voyage 429) |
| Routing accuracy | 1.00 (21/21) |
| Recall@K (11 queries with expectations) | 1.00 |
| Precision | 0.46 |
| Unauthorized exposures | 0 |
| Irrelevant query returned nothing | 1/1 |
| Injected instruction fenced | yes |
| Latency, mean / p95 | 855 ms / 1,357 ms (includes the Voyage query embedding over the internet) |
| Context tokens per search, mean | 1,161 |
| Indexing tokens (fixtures + skills) | 23,073 |

An earlier run in the same setup, where most queries hit Voyage's 429 and ran keyword-only, measured recall@K 0.50,
precision 0.32, routing 0.905 (before the routing patterns were extended), mean latency 3,943 ms (time lost waiting
on Voyage timeouts before the breaker existed).

**Read these numbers with care**: the fixture set is small (6 fixture documents plus the 21 skill files), written for
this evaluation, and the Voyage account is on the reduced free tier. Precision is low mostly because related skill
chunks (e.g. the CMA skill) are returned alongside the expected fixture; that is often useful context, but it costs
tokens. This is a regression baseline, not a measure of quality on production data. Run it again after real data is
indexed and after any change to chunking, top-K or `RAG_MIN_SIMILARITY`.

## Manual checks before enabling in production

1. `kohda-rag search`: a how-to question, a listing you own, a listing you don't (as `kohda-rag search --email`).
2. Hub chat as an agent: "what feedback did buyers give on <my listing>" shows "From the Hub" links that open.
3. Slack DM vs a channel: the channel answer must not use listing knowledge.
4. Admin panel › Kohda usage: costs still add up; Knowledge › Overview counts match `kohda-rag status`.
