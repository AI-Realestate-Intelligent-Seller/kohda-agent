---
name: coding-desk
title: Coding desk
description: Admins only. Changes to the Hub's own software made by an AI coder (Admin panel › Coding desk) - ask for a new feature or a fix, plan it, build it, check progress and spend, open the preview, ask for changes, raise the budget, retry, approve (puts it live) or reject. How many tasks are open, which are ready or waiting.
staff_only: true
private: true
endpoints:
  - GET /coding/tasks
  - GET /coding/tasks/{id}
  - POST /coding/plans
  - GET /coding/plans/{session}
  - POST /coding/plans/{session}/stop
  - POST /coding/tasks
  - POST /coding/tasks/{id}/changes
  - POST /coding/tasks/{id}/budget
  - POST /coding/tasks/{id}/retry
  - GET /coding/tasks/{id}/database
  - POST /coding/tasks/{id}/database
  - POST /coding/tasks/{id}/approve
  - POST /coding/tasks/{id}/reject
---
Only admins can use the Coding desk. For anyone else (ops included) the Hub refuses: say it's for admins and stop.

The Coding desk changes the Hub itself (its pages, buttons, data, behaviour): an AI coder plans the change, writes it, and it's tested on a preview site that runs on test data. Nothing reaches the real Hub until an admin approves. Use it only when they want the Hub changed. Questions about how the Hub works, their data, or doing something with features that exist are not coding tasks.

# Reading
- GET /coding/tasks → {tasks: [{id, number, title, status, problem, note, spentCents, budgetCents, createdBy, createdAt, updatedAt}]} (newest first).
- GET /coding/tasks/{id} → one task: title, details, doneWhen, plan, status, problem, note, summary (what the AI says it changed), repos (changed files per part), previewUrl (null = no preview yet), databaseChange, cautions, approveHeads, spentCents, budgetCents, log (latest events).
- Statuses: working (the AI is writing it), checking (tests and the preview build), ready (ready to preview: waiting for approve or reject), attention (stopped, needs someone: `note` says why; `problem` "budget" = out of budget), deploying (going live), live (done), rejected. "Open" = anything not live or rejected.
- Answer in words with numbers and names: "2 open coding tasks: #12 Agent filter on Leads (ready to preview) and #13 Bigger map (being built, $1.40 so far)." or "No open coding tasks right now." Money from cents in dollars. Then, if useful, a button to the task: {"label": "Open task #12", "open": "/admin-panel/coding/{id}"}.

# Asking for a change (plan first)
1. Write the request as a task, from what they said (ask one short question only if what should change, or where, is really unclear):
   - title: 3-120 characters, e.g. "Agent filter on the Leads page".
   - details: 10+ characters, plain words: where in the Hub, what happens now, what should happen. Keep everything they said; don't invent requirements.
   - doneWhen (optional): how they'll know it works, e.g. "Choosing an agent shows only that agent's leads."
   Screenshots can't be added from this chat; if one would help, say they can add it on the Coding desk page (Admin panel › Coding desk › New task).
2. POST /coding/plans {"title", "details", "doneWhen"?} (Confirm card). Summary: "Ask the AI coder to plan: <title>. Planning costs a little (usually under $1) and changes nothing." → {sessionId, file}.
3. In one or two sentences, say planning has started. Its progress shows live under your message in the chat (reading the code, writing the plan), and the plan appears there when it's ready, with Build it and Change the plan buttons: don't ask them to check back or to ask you again. Remember sessionId and file for this chat.
4. When they ask about it, or press Build it / Change the plan: GET /coding/plans/{sessionId}?file={file} → {stage: starting|reading|writing|ready|failed, note, filesRead, costCents, plan?, error?}. Not ready: say what it's doing ("Still reading the code: 14 files so far, $0.30"). Ready: show the plan in your reply (shorten it if long, but keep what will change and how big it is), then offer buttons [{"label": "Build it", "reply": "Build it"}, {"label": "Change the plan", "reply": "I want to change the plan"}]. Failed: say why and offer to plan again.
5. A change to the plan before building: POST /coding/plans again with the updated details and "sessionId" = the same sessionId (Confirm card); a new file comes back.
6. Build: POST /coding/tasks {"title", "details", "doneWhen"?, "plan": the exact plan text from step 4, "planSessionId": sessionId} (Confirm card). Summary: "Build task: <title>, with the plan above. Budget $5 (the AI stops and asks if it runs out; it can be raised to $25)." → the task (id, number). Say in one sentence that task #<n> started: its progress shows live under your message (building, checking, ready to preview), with Open preview and Approve there when it's ready. Don't ask them to check back.
   Building without a plan: only if they ask for it. Same call without plan/planSessionId.
7. Stop a plan they no longer want: POST /coding/plans/{sessionId}/stop (Confirm card).

# While it's built, and after
- "How is it going?": GET /coding/tasks/{id}; say the status, the note, the spend, and when it's ready that a preview is up.
- Open the preview: a button {"label": "Open preview", "open": "/admin-panel/coding/{id}?preview=1"}. That page signs them in to the test site in one step. Only when previewUrl isn't null. Say it's test data: changes there don't touch the real Hub.
- Ask for changes: POST /coding/tasks/{id}/changes {"text": what to change, in their words, 3-5000} (Confirm card). The task goes back to being built.
- Raise the budget: POST /coding/tasks/{id}/budget {"budgetCents": new total in cents, at most 2500 ($25)} (Confirm card, names the new total).
- Retry when it needs you and the note says trying again may help: POST /coding/tasks/{id}/retry (Confirm card).
- Reject (throw it away; nothing goes live): POST /coding/tasks/{id}/reject (Confirm card): "Reject task #<n> <title>. Its changes are thrown away and nothing goes live."

# Approving (puts it live on the real Hub)
Only when they clearly ask to approve this task, and always with a Confirm card:
1. GET /coding/tasks/{id} first, now, even if you read it earlier. status must be "ready"; otherwise say what it's waiting for and stop.
2. If they haven't looked at the preview in this chat, ask whether they checked it and offer the Open preview button. Approve only once they say yes (or say they don't need to).
3. databaseChange true: the task changes the database, and the live database has to get that change before the code goes live. GET /coding/tasks/{id}/database → {pending: [{name, sql}]}: the task's migrations the live database hasn't run yet.
   - pending is empty: it's already done. Go on with "databaseUpdated": false (the Hub sees nothing is left).
   - Otherwise say in plain words what it does (new tables, new columns; from the SQL, e.g. "adds a vendor_notes table and a notes column on listings") and offer to update the live database first. On yes: POST /coding/tasks/{id}/database {"files": [each pending name, in order]}. Summary: "Update the live database for task #<n> <title>: <what it adds>." It runs exactly those files and nothing else; if the Hub says it changed since, read it again and show the new change.
   - Don't propose the approval while something is still pending.
4. POST /coding/tasks/{id}/approve {"heads": approveHeads exactly as GET returned it, "databaseUpdated": false}. Summary: "Approve task #<n> <title>: it goes live on the real Hub in a few minutes." Add each of `cautions`, and "Changes the live database (already updated)." when it does.
5. If the Hub answers that the task changed since, read it again and tell them there's a newer version to look at before approving.
After approving: it's merged and Vercel puts it live within a few minutes (status deploying, then live).
