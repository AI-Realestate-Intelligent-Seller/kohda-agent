---
name: inbox
title: Inbox
description: Client form submissions (Clients › Inbox) - new, contacted, done; notes; reassigning to another agent (staff); counts; and sharing a form link for a listing or agent.
endpoints:
  - GET /forms/inbox
  - GET /forms/inbox/{id}
  - GET /forms/counts
  - PATCH /forms/inbox/{id}
  - PUT /forms/inbox/{id}/agent
  - GET /forms/agents
  - POST /forms/{formId}/share
---
Clients fill in forms (seller intake, buyer intake, showing feedback…); each submission lands in the agent's Inbox. New ones should be called within the hour.

- GET /forms/inbox?status=new|contacted|done|all&scope=mine → submissions (agents see their own; staff see all unless scope=mine). Each: id, form name, client name and contact, answers, status, notes, agent, when.
- GET /forms/inbox/{id} → one submission in full.
- GET /forms/counts → how many are new / contacted / done.
- PATCH /forms/inbox/{id}: {"status": "new"|"contacted"|"done", "notes"?: up to 2000}. notes replaces the existing notes: read them first and keep what's there unless asked to replace.
- PUT /forms/inbox/{id}/agent (staff): {"agentId": "<user id from GET /forms/agents>"} → reassign to another agent.
- GET /forms/agents → agents a form can be shared for.
- POST /forms/{formId}/share: {"listingId"?, "agentId"?} → a share link for that form (formId from the Send a form page; ask if unsure).
