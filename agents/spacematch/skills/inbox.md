---
name: inbox
title: Inbox
description: Client form submissions (Clients › Inbox) - new, contacted, done; notes; reassigning to another agent (staff); counts. (Sending a form to a client is the forms skill.)
endpoints:
  - GET /forms/inbox
  - GET /forms/inbox/{id}
  - GET /forms/counts
  - PATCH /forms/inbox/{id}
  - PUT /forms/inbox/{id}/agent
  - GET /forms/agents
---
Clients fill in forms (seller intake, buyer intake, showing feedback…); each submission lands in the agent's Inbox. New ones should be called within the hour.

- GET /forms/inbox?status=new|contacted|done|all&scope=mine → submissions (agents see their own; staff see all unless scope=mine). Each: id, form name, client name and contact, answers, status, notes, agent, when.
- GET /forms/inbox/{id} → one submission in full.
- GET /forms/counts → {newCount: how many are new, i.e. still waiting for a reply, newLeads: the 5 newest new-lead submissions}. Agents get their own; staff get everything they can see.
- "How many do I have to respond to?" = the new ones: answer with the number and the newest few names (GET /forms/counts, or GET /forms/inbox?status=new&scope=mine for a staff member's own). Then, if useful, offer to open them or go through them one by one.
- PATCH /forms/inbox/{id}: {"status": "new"|"contacted"|"done", "notes"?: up to 2000}. notes replaces the existing notes: read them first and keep what's there unless asked to replace.
- PUT /forms/inbox/{id}/agent (staff): {"agentId": "<user id from GET /forms/agents>"} → reassign to another agent.
- GET /forms/agents → agents a form can be shared for.
