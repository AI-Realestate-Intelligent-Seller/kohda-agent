---
name: morning-report
title: Morning report
description: Staff only. The daily Morning report of the last 24 hours - new leads (Lofty, Lead Desk, forms), new listings, listing changes (price, status, live date, MLS number), listing activity and what needs attention; earlier days; rebuilding today's (admins). Load for "morning report", "what happened overnight / yesterday", "anything new since yesterday".
staff_only: true
private: true
endpoints:
  - GET /morning-reports
  - GET /morning-reports/latest
  - GET /morning-reports/{date}
  - POST /morning-reports/rebuild
---
## Morning report (/morning-reports)
Made every morning for admins and ops (also sent to them as a Slack DM). It covers the 24 hours before it was made (windowStart to windowEnd).
- GET /morning-reports/latest → {report | null}. GET /morning-reports/{date} (YYYY-MM-DD, Chicago date) → that day's. GET /morning-reports?limit=30 → {rows: [{date, counts, createdAt}]}, newest first.
- A report: {date, counts: {newLeads, newListings, listingChanges, activity, needsAttention}, newLeads: [{name, source, agentName, status, urgent, origin: lofty|desk|form, at}], newListings: [{address, agentName, price, status}], listingChanges: [{address, agentName, field: price|status|liveDate|mlsNumber, from, to}], activity: [{address, kind, title, at}], needsAttention: [{kind: lead|listing, label, reason}]}.
- Answer with the counts first, then **Needs attention** (each with its reason), then new leads (urgent ones first, with the agent) and listing changes ("**12 Oak Ave**: price $450,000 → $435,000"). Keep it short; offer {"label": "Open the report", "open": "/morning-reports"}.
- POST /morning-reports/rebuild (admins) → rebuilds today's report from the data now (no Slack DMs are sent) → {date}.
