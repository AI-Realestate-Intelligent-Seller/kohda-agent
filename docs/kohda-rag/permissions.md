# Permissions

RAG can only narrow what Kohda sees. It never grants an operational permission: every action still goes through the
Hub API as the person, with the existing Confirm cards and blocked-route list.

## Identity

`Scope` is built from the authenticated caller Node forwards (`X-Kohda-User`: id, email, role) and the channel
(`X-Kohda-Channel`). Nothing the model writes (a user id in a tool argument, an email inside a document) is used for
access. The organization is `RAG_ORGANIZATION_ID`; every table row carries it and every query filters on it.

## Document visibility

| Visibility | Who can retrieve it |
| --- | --- |
| `org` | anyone in the organization |
| `staff` | admin and ops (not in a shared Slack channel) |
| `admin` | admins (not in a shared Slack channel) |
| `restricted` | only people matching a row in `document_permissions` (see below) |
| `technical` | admins, only when `RAG_TECHNICAL_INDEX_ENABLED=true`, never in a shared Slack channel |

A knowledge base can also limit itself to roles (`configuration.roles`); the technical base is `["admin"]`. Inactive
knowledge bases and sources are excluded.

## Listing-scoped knowledge (live)

Listing feedback, CMA reports and listing plans are `restricted` with a `("listing", <listing id>)` permission and
`entity_type = 'listing'`. Whether someone may see that listing is checked **in SQL at query time** against the Hub
tables, with the Hub's own rule:

- staff (admin / ops): the listing exists;
- otherwise: `listings.agent_email` is the person's email, **or** the person is the active broker of that agent
  (`users.broker_id` = them and `broker_status = 'active'`).

So a reassigned listing, a broker link that ends, or a deleted listing changes access on the very next question,
before any re-index. A pending broker gets nothing.

## Channels

| Channel | Header value | Rules |
| --- | --- | --- |
| Hub chat | `web` | the person's full scope |
| Slack DM | `slack_dm` | the person's full scope |
| Slack channel | `slack_channel` | shared audience: only `org` documents; no listing/CMA/plan knowledge, no staff/admin/technical, no memory |
| Coding desk | `coding` | admin scope; technical context through `/rag/technical-context` |

## Defense in depth

- Filters are inside every search query (vector, keyword, exact) and in `get_document`, not applied afterwards.
- Only query embeddings are cached (keyed by text: a vector isn't private). Search results are never cached, so every
  search runs with the asker's own filters (tested: the same question from two agents returns different results).
- RLS is enabled with no policies on all `ai` tables (Supabase API roles see nothing).
- Retrieved text is fenced as untrusted reference material; instructions inside it are not followed.
- Admin endpoints require role `admin` twice: Node (`requireRole("admin")` + a path allowlist) and Kohda (`Staff`/admin
  dependency on each route).
- Retrieval logs store a hash of the question, never its text.

All of the above is covered by tests in `tests/test_rag.py` (see testing-and-evaluation.md).
