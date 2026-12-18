"""Where knowledge comes from. Each connector yields SourceDocs: stable identity, text, metadata and who may read it.

Only explicit allowlists are read:
  skills               the agent folder: skills/*.md bodies (how each area of the app works) and the AGENT.md sections
                       listed under rag_sections. Staff-only skills stay staff-only.
  docs                 Markdown/text/PDF files under RAG_DOCS_PATHS (empty by default)
  code                 files under RAG_TECHNICAL_PATHS, only with RAG_TECHNICAL_INDEX_ENABLED; admins only; never .env,
                       keys, dependencies, builds or binaries; lines that look like secrets are redacted
  hub_cma              published (and superseded) CMA Builder reports: the written analysis, not seller contact details
  hub_listing_events   each listing's showing feedback and activity notes, as one document per listing
  hub_listing_plans    finished neighborhood and marketing plans
  hub_email_templates  email templates the team approved (status 'team')
  upload               documents an admin uploads in the Knowledge admin page

Hub records are readable only by people who can see that listing in the Hub (checked live, see rag/access.py). Nothing is
read from tables not listed here, and no seller phone numbers or emails are put into documents.

One file per kind: agent_folder.py (skills), files.py (docs, code), hub.py (the hub_* sources). Uploads are read by
ingestion/indexing.py directly. CONNECTORS below is the registry: source type → what reads it.
"""

from kohda.rag.ingestion.sources.agent_folder import skills_docs
from kohda.rag.ingestion.sources.base import BUILTIN, SourceDoc
from kohda.rag.ingestion.sources.files import (
              SECRET_LINE,
              code_files,
              docs_files,
              excluded,
              pdf_pages,
              redact,
)
from kohda.rag.ingestion.sources.hub import (
              current_ids,
              hub_cma,
              hub_email_templates,
              hub_listing_events,
              hub_listing_plans,
)

__all__ = ["BUILTIN", "CONNECTORS", "FILE_SOURCES", "SECRET_LINE", "SourceDoc", "current_ids", "excluded", "pdf_pages", "redact", "skills_docs"]

CONNECTORS = {"skills": skills_docs, "docs": docs_files, "code": code_files, "hub_cma": hub_cma,
              "hub_listing_events": hub_listing_events, "hub_listing_plans": hub_listing_plans, "hub_email_templates": hub_email_templates}
FILE_SOURCES = {"skills", "docs", "code"}  # always read whole (no 'since'); deletions found by comparing identities
