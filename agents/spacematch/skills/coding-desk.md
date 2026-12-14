---
name: coding-desk
title: Coding desk
description: Admins only. The AI coding tasks that change the Hub's own software (Admin panel › Coding desk) - how many are open, which are being built, ready to preview, waiting for someone, live or rejected; one task's details and spend. Read-only here.
staff_only: true
endpoints:
  - GET /coding/tasks
  - GET /coding/tasks/{id}
---
Only admins can see the Coding desk. For anyone else (including ops) the Hub refuses: say it's for admins.

- GET /coding/tasks → {tasks: [{id, number, title, status, problem, note, spentCents, budgetCents, createdBy, createdAt, updatedAt}]} (newest first, up to 200).
- GET /coding/tasks/{id} → one task in full: its plan, changed files, preview, checks, spend.

Statuses: working (the AI is building it), checking (tests and the preview build), ready (ready to preview, waiting for an admin to approve or reject), attention (stopped: it needs someone, `note` says why; `problem` "budget" = out of budget), deploying (going live), live (done), rejected (thrown away).
"Open" means anything not live or rejected.

Answer with the numbers and names in your reply, e.g. "2 open coding tasks: #12 Agent filter on Leads (ready to preview) and #13 Bigger map (building, $1.40 so far)." or "No open coding tasks right now. 6 are live and 4 were rejected." Money from cents in dollars. Then, if useful, one button to the task (/admin-panel/coding/{id}) or the desk (/admin-panel/coding).

Starting, approving or rejecting a task isn't done in this chat: in the Hub that's Admin panel › Coding desk; in Slack, a message to the Hub bot asking for the change.
