# Implementation status

As of 2026-12-15. "Verified" means exercised by automated tests on an isolated database or by a real run, as stated.
Nothing has been deployed, migrated on Supabase, or indexed from production data.

Legend: [x] done and verified · [~] done, verified only by type-check/build or partially · [ ] not done · [!] blocked

## Foundation

- [x] Configuration (`RAG_*`, `VOYAGE_API_KEY`), validation, `.env.example` (tests)
- [x] Additive migration `0001` + rollback; dry run; idempotent (applied 2× on the local test database)
- [ ] Migration applied to Supabase: **not run** (deployment.md step 1, for you to run)
- [x] RLS enabled with no policies on `ai` tables

## Ingestion

- [x] Allowlisted sources only; skills, AGENT.md `rag_sections`, docs folders, Hub connectors (CMA, listing events, listing plans, team email templates), uploads (tests)
- [x] Chunking with contextual headers; Markdown and code (tests)
- [x] Versioning, atomic publish, failure keeps old version, embedding reuse, idempotency (tests)
- [x] Incremental sync with cursor, deletion reconcile, dry run, job queue, retries (tests)
- [x] Code indexing with exclusions and secret redaction (tests); [ ] not enabled or run on the real repository
- [~] PDF extraction (`pypdf`): code path present, rejection of fake PDFs tested, no real PDF tested
- [~] Background worker and schedule: code present; not exercised by tests
- [ ] Event-driven re-index: `POST /rag/events` exists but the backend does not call it yet (scheduled/manual sync only)

## Retrieval

- [x] Hybrid vector + full text + exact identifiers, RRF, relevance threshold, per-document cap, token budget (tests)
- [x] Fallback to keyword-only when Voyage fails; interactive circuit breaker (tests + real 429s)
- [x] Routing (no retrieval for greetings / live questions) (tests, eval 21/21)
- [x] Evaluation set of 21 scenarios and `kohda-rag eval`; real Voyage run recorded in testing-and-evaluation.md
- [~] Voyage rerank: implemented, off by default, not tested against the real API

## Security and permissions

- [x] Identity from Node only; organization isolation; live listing access incl. brokers; technical admin-only; Slack channel restrictions (tests)
- [x] Untrusted-content fencing; no secrets in memory; question text never logged (tests)
- [x] Admin routes 403 for agents and ops, in Kohda (tests) and Node (`requireRole("admin")` + path allowlist, type-checked)

## Memory

- [x] `ai.memories`: per-person, dedupe, near-duplicate update, limits, expiry, refusal of secrets, HTTP routes, legacy import (tests)
- [~] Conversation summaries: implemented, off by default; not tested (needs an Anthropic call)
- [ ] Memory management for non-admins in the Hub UI: people can manage notes by asking Kohda; the page is in the admin panel only

## Channels and UI

- [x] Hub chat: automatic retrieval, tools, citations → references (chat e2e test with scripted model)
- [~] Hub chat "From the Hub" list (`AssistantPanel.tsx`): builds; not checked in a browser
- [~] Slack: `slack_dm` / `slack_channel` channel header and "From the Hub" block: type-checked; not tested in Slack
- [~] Coding desk technical hints (`/rag/technical-context`): type-checked, coding tests pass; useful only once code is indexed
- [~] Admin Knowledge page (8 tabs) and navigation: builds; not checked in a browser
- [ ] Kohda usage page columns for embedding/rerank tokens and retrievals (API returns them; page doesn't show them)

## Usage and cost

- [~] Embedding/rerank tokens and retrievals counted per question in `kohda.usage`, Voyage cost added to the cost figure (the retrievals count is tested; the token and cost arithmetic is not)
- [x] Per-job and per-retrieval token logging

## Prompt and skills

- [x] Skills classified; skill bodies and "Hub pages" indexed; executable endpoint lists unchanged
- [x] `RAG_PROMPT_MODE=lean` implemented; measured: lean ≈ 1% smaller system prompt, full ≈ 6% larger (estimates, skills-migration.md)

## Blocked / needs a decision

- [!] Voyage account has no payment method: limited to 3 requests/min and 10K tokens/min. Indexing real data and normal search volume need it.
- [ ] Production rollout steps (migrate, enable, index) per deployment.md
- [ ] `RAG_SUMMARY_MODEL` uses Anthropic (Haiku) when summaries are enabled: confirm before turning on
