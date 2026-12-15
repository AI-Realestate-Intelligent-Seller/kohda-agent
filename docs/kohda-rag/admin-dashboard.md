# Admin dashboard: Knowledge

Admin panel › Team › **Knowledge** (`/admin-panel/knowledge`, `frontend/src/admin/pages/KnowledgePage.jsx`, RTK Query
endpoints in `frontend/src/admin/services/knowledgeApi.js`). Admins only: Node checks the role and an allowlist of
paths before proxying to Kohda, and Kohda checks again. Every number on the page comes from the database; nothing
is sample data. When RAG is off or not migrated, the page says so.

| Tab | Shows / does |
| --- | --- |
| Overview | Configuration problems, provider and model, search settings, knowledge bases, documents (indexed / failed), chunks (and how many are keyword-only), pending / failed jobs, searches and average latency, embedding tokens (indexing vs questions), last successful sync (last 30 days) |
| Sources | Each source with status, last sync, last error; **Sync changes**, **Dry run**, **Re-index all**, turn off / on |
| Documents | Filter by source, status, search text; open a document: extracted text, metadata, chunks with their contextual header and whether each has an embedding, permissions; **Re-index**, **Delete**. Upload a `.md`, `.txt` or `.pdf` (≤ 8 MB) with a visibility |
| Search playground | Run a query with your own scope, as the web or a Slack channel would; see the chunks with their similarity and fused scores, and the exact context Kohda would get |
| Sync jobs | Queue, status, counts, tokens, errors; **Retry** |
| Retrieval history | Recent searches: channel, strategy, chunks, latency, tokens, cache, error (question text is not stored) |
| Knowledge bases | Enable / disable a base; roles it is limited to |
| My memory | Your own notes; edit or delete (memory feature) |

Destructive actions (delete a document, delete a note) ask for confirmation in the admin panel's own dialog.

Kohda's usage API (`/usage`, used by Admin panel › Team › Kohda) now also returns embedding tokens, rerank tokens and
retrievals per person and includes Voyage cost in the cost figure. The Kohda page doesn't show the new columns yet.
