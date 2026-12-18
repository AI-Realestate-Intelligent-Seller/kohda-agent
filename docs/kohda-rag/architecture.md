# Kohda RAG: architecture

Kohda answers in the Hub chat, in Slack and in the Coding desk chat. All three already reach the same service
(the Node backend proxies `/api/v1/assistant/*` to Kohda's `/ask`, with the caller's identity in `X-Kohda-User` and
`X-Kohda-Forward`). So knowledge search lives inside Kohda, once, and every channel gets it. Nothing about the
existing tools, Confirm cards or Slack routing (`feature:` / `bug:` / `ask:`) changed.

```
Hub chat ──┐
Slack ─────┼─► Node /api/v1/assistant/* ──► Kohda /ask ──► LangGraph agent ──► Claude (Opus 5.5)
Coding desk┘   (X-Kohda-Channel: web |                       │      │
                slack_dm | slack_channel | coding)           │      ├─ api_read / api_action (Hub API as the person, Confirm)
                                                             │      ├─ search_knowledge / get_document / search_memories  (new)
                                                             │      └─ remember / forget / web search ...
                                                             ▼
                                              kohda.rag (Python, same process)
                                              ├─ retrieval.py         hybrid search + RRF + access filters
                                              ├─ access.py            Scope, live listing checks
                                              ├─ embeddings.py        Voyage (voyage-4, 1024 dims)
                                              ├─ ingestion/
                                              │   ├─ indexing.py      ingest, versions, jobs, worker
                                              │   ├─ chunking.py      sections, code units, context headers
                                              │   └─ sources/         allowlisted sources only (registry in __init__)
                                              ├─ memory/
                                              │   ├─ memories.py      ai.memories
                                              │   └─ summarize.py     long-chat summaries
                                              └─ evaluation/          kohda-rag eval + queries.yaml
                                              (routes: api/routes/memories.py, api/routes/knowledge.py)
                                                             │
                                              Postgres (same KOHDA_DATABASE_URL) ── schema `ai` + pgvector
```

## One question, step by step

1. Node authenticates the person and forwards to Kohda with the channel (`X-Kohda-Channel`). Kohda builds a
   `Scope` from the **authenticated caller** (organization, user id, email, role, channel), never from model output.
2. `needs_knowledge()` (regexes, no model call) decides whether to look things up first. Greetings, thanks and
   questions about current numbers ("how many leads today") skip retrieval; those go to the live Hub API tools.
3. If it does, `Retriever.search()` runs vector, keyword and exact-identifier searches in parallel, each already
   filtered by organization and access, fuses them with Reciprocal Rank Fusion, drops weak matches, caps chunks per
   document and fits a token budget. The result is added to the question as a fenced `<source id="S1">` block marked
   as untrusted reference material.
4. The model can search again with `search_knowledge`, open a whole document with `get_document`, or check the
   person's notes with `search_memories`, bounded by `RAG_MAX_RETRIEVAL_ITERATIONS` and duplicate detection.
5. The answer cites `[S1]`. `present()` turns citations into a "From the Hub" list (title + Hub link only when the
   document really has one). Slack shows the same list under the answer.
6. Usage (embedding tokens, rerank tokens, retrievals, cost) is added to `kohda.usage`; a retrieval log row stores a
   hash of the question, the chunk ids and scores (never the question text).

## What decides where things live

| Concern | Where |
| --- | --- |
| Live, current data (today's leads, a listing's price now) | Hub API tools (`api_read`), unchanged |
| How the Hub works, procedures, page guide | `hub-help` and `hub-docs` knowledge bases |
| Listing history (feedback, CMA reports, marketing plans) | `listings`, `cma`, `marketing` knowledge bases, entity-scoped |
| Source code | `technical` knowledge base, admins only, off by default |
| What one person told Kohda to remember | `ai.memories` (memory feature) |
| Actions | Hub API tools with Confirm cards, unchanged; RAG never grants permissions |

## Failure behaviour

RAG never blocks an answer. If Voyage is down or rate limited, searches fall back to keyword + exact matching (an
interactive circuit breaker skips Voyage for 60 s after a retryable error). If the `ai` schema is missing,
`rag.start()` logs the problem and Kohda runs exactly as before. `RAG_ENABLED=false` (the default) removes every RAG
code path from a request.
