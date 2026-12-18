"""What every source yields (SourceDoc), and the knowledge bases and sources Kohda creates on its own (BUILTIN)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SourceDoc:
    identifier: str
    title: str
    document_type: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    visibility: str = "org"
    source_url: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    permissions: list[tuple[str, str]] = field(default_factory=list)
    pages: list[str] | None = None


BUILTIN = [
    # (kb slug, kb name, category, kb configuration, source type, source name, reference, needs)
    ("hub-help", "Hub help", "application", {}, "skills", "Kohda skill guides and Hub pages", "agent-folder", None),
    ("hub-docs", "Hub documentation", "application", {}, "docs", "Approved documentation files", "docs-paths", "docs"),
    ("listings", "Listings knowledge", "listings", {}, "hub_listing_events", "Showing feedback and listing activity", "public.listing_events", "hub"),
    ("cma", "CMA reports", "cma", {}, "hub_cma", "Published CMA Builder reports", "public.cma_reports", "hub"),
    ("marketing", "Marketing", "marketing", {}, "hub_listing_plans", "Neighborhood and marketing plans", "public.listing_plans", "hub"),
    ("marketing", "Marketing", "marketing", {}, "hub_email_templates", "Team-approved email templates", "public.email_templates", "hub"),
    ("technical", "Technical knowledge", "technical", {"roles": ["admin"]}, "code", "Approved repository paths", "technical-paths", "technical"),
    ("uploads", "Uploaded documents", "uploads", {}, "upload", "Documents uploaded by admins", "admin-upload", None),
]
