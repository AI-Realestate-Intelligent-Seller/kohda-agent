# Admin dashboard: Knowledge

Admin panel › Team › **Knowledge** (`/admin-panel/knowledge`, `frontend/src/admin/pages/KnowledgePage.jsx`, RTK Query
endpoints in `frontend/src/admin/services/knowledgeApi.js`). Admins only: Node checks the role and an allowlist of
paths before proxying to Kohda, and Kohda checks again. Every number on the page comes from the database; nothing
is sample data. When RAG is off or not migrated, the page says so.

| Tab | Shows / does |
| --- | --- |
| Overview | Configuration problems, provider and model, search settings, knowledge bases, documents (indexed / failed), chunks (and how many are keyword-only), pending / failed jobs, searches and average latency, embedding tokens (indexing vs questions), last successful sync (last 30 days) |
| Sources | Each source with status, last sync, last error; **Sync changes**, **Dry run**, **Re-index all** |
| Documents | Filter by status and search text; **Remove** a document. Upload a `.md`, `.txt` or `.pdf` (≤ 8 MB) with a visibility |
| My memory | Your own notes; edit or delete (memory feature) |

Everything else is the `kohda-rag` command line (`rag/cli.py`; its routes are in `api/routes/knowledge.py`): test searches (`search --email … --role …`), jobs
(`retry-failed`, `rebuild-embeddings`, `reconcile`), one document (`reindex-document`). Knowledge bases, turning a
source off, retrieval logs and document detail have no screen or route: use SQL on schema `ai` if ever needed.

Destructive actions (delete a document, delete a note) ask for confirmation in the admin panel's own dialog.

Kohda's usage API (`/usage`, used by Admin panel › Team › Kohda) now also returns embedding tokens, rerank tokens and
retrievals per person and includes Voyage cost in the cost figure. The Kohda page doesn't show the new columns yet.
