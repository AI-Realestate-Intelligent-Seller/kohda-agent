# Troubleshooting

Start with `uv run kohda-rag status` (or Admin panel › Team › Knowledge › Overview): it lists configuration problems,
whether the migration is applied, counts, and failing jobs. Secrets are never printed.

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Logs: `RAG off: RAG migrations not applied (0001)` | Schema not created | `uv run kohda-rag migrate` |
| Logs: `RAG off: The index holds N-dimension vectors but RAG_EMBEDDING_DIMENSIONS is M` | `RAG_EMBEDDING_DIMENSIONS` differs from the column | Set it back, or add a migration for the new size and `rebuild-embeddings` |
| Voyage `429 ... reduced rate limits of 3 RPM and 10K TPM` | No payment method on the Voyage account | Add one in the Voyage dashboard. Until then searches fall back to keyword-only and indexing is slow (it waits ≥ 20 s after each 429) |
| Playground shows no similarity scores (keyword-only) | Voyage failed or breaker open (60 s after a 429/timeout) | Check the Voyage key and limits; it recovers on its own |
| Voyage `401` | Wrong or revoked key | Replace `VOYAGE_API_KEY`; restart |
| Chunks "keyword-only" on the Overview | Embedding failed during indexing | `uv run kohda-rag rebuild-embeddings` |
| A document is `failed` | Extraction or embedding error (see its `last_error`) | Fix the cause, then Re-index; the previous version stays searchable meanwhile |
| An agent can't find their listing's CMA | Not published, not synced yet, or not their listing | `sync hub_cma`; check `listings.agent_email`; the playground runs with *your* scope, so use `kohda-rag search ... --email them@... --role agent` |
| Something deleted in the Hub still appears in the index | Access is already enforced live; the index is tidied on the next sync | `uv run kohda-rag reconcile` |
| Nothing found in a Slack channel | By design: channels only search organization-wide knowledge | Ask in a DM with Kohda |
| Jobs stuck `running` | Worker restarted mid-job | The worker requeues jobs `running` for over 30 minutes; failed ones: `retry-failed` |
| Knowledge page: "Knowledge search is off: <reason>" | `RAG_ENABLED` false, migration missing, or Kohda not restarted | Follow the reason shown; restart |
| Knowledge page 403 | Not an admin | Only admins can open it |
| Upload rejected | Over 8 MB or not `.md` / `.txt` / `.pdf` | Split or convert it |
| Scanned PDF has no text | `pypdf` extracts text only, no OCR | Upload a text PDF or Markdown |

Debugging retrieval quality: use the Search playground (scores per chunk), `uv run kohda-rag search "..." --email ...`,
and `uv run kohda-rag eval` before and after changing `RAG_MIN_SIMILARITY`, `RAG_CHUNK_SIZE` or top-K values.
