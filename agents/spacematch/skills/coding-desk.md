---
name: coding-desk
title: Coding desk
description: Admins only. Code changes made by an AI coder (Admin panel › Coding desk), in the Hub's own software or in one of the admin's own GitHub repositories (connected in Settings) - ask for a new feature or a fix, plan it, build it, check progress and spend, open the preview or pull request, ask for changes, raise the budget, retry, approve (puts it live / merges it) or reject. How many tasks are open, which are ready or waiting.
staff_only: true
private: true
endpoints:
  - GET /coding/tasks
  - GET /coding/repos
  - GET /coding/tasks/{id}
  - POST /coding/plans
  - GET /coding/plans/{session}
  - POST /coding/plans/{session}/stop
  - POST /coding/tasks
  - POST /coding/tasks/{id}/changes
  - POST /coding/tasks/{id}/budget
  - POST /coding/tasks/{id}/retry
  - GET /coding/tasks/{id}/database
  - POST /coding/tasks/{id}/approve
  - POST /coding/tasks/{id}/reject
---
Only admins can use the Coding desk. For anyone else (ops included) the Hub refuses: say it's for admins and stop.

The Coding desk changes the Hub itself (its pages, buttons, data, behaviour), and you, Kohda, too: an AI coder plans the change, writes it in the website, the API and (when the feature needs it) Kohda, and it's tested on a preview site that runs on test data. Kohda's part has no preview: only its automatic checks test it, and the preview still talks to the live Kohda. Nothing reaches the real Hub until an admin approves; Kohda's part then goes live on Render (a minute or two later than the website). Use it only when they want code changed. Questions about how the Hub works, their data, or doing something with features that exist are not coding tasks.

It can also change one of the admin's **own GitHub repositories** (connected in Settings › App connections): then the AI works in that repository alone, there is no preview and no test data, the Hub opens a pull request there, and Approve merges it into that repository's main branch. Such a task is the asking admin's alone: other admins don't see it.

# Which code (always settle this first)
GET /coding/repos → {connected, needsReconnect, repos: [{fullName, private}]}: the repositories this admin can have changed.
- The request names or clearly describes one of those repos (its name, owner/name, or what it is, e.g. "my portfolio site" for sajeel/portfolio-site) → that repo.
- It's about the Hub (leads, listings, CMA, inbox, admin panel, agents, you, Slack) or names no repository → the Hub.
- It could be more than one of these → ask before planning: "Which code is this for?" with buttons [{"label": "SpaceMatch Hub", "reply": "It's for the SpaceMatch Hub"}, {"label": "<fullName>", "reply": "It's for <fullName>"}, …] (the Hub plus up to 4 closest repos).
- They name a repository that isn't in the list: say their GitHub connection can't push to it (or isn't connected / needs a reconnect, from the answer), and that it's fixed in Settings › App connections.
Send `"repo": "<fullName>"` with every POST /coding/plans and POST /coding/tasks for a personal repo; leave it out for the Hub. Every plan you show starts with a line "Repo: <fullName>" or "Repo: SpaceMatch Hub". If they say it's the wrong one, plan again with the other repo (a new plan: leave out sessionId).

# Reading
- GET /coding/tasks → {tasks: [{id, number, title, status, problem, note, spentCents, budgetCents, createdBy, createdAt, updatedAt}]} (newest first).
- GET /coding/tasks/{id} → one task: title, details, doneWhen, plan, status, problem, note, summary (what the AI says it changed), repos (changed files per part: backend = the API, frontend = the website, kohda = you; kohda only when it changed), previewUrl (null = no preview yet), databaseChange, cautions, approveHeads, spentCents, budgetCents, log (latest events).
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
5. A change to the plan before building: POST /coding/plans again with the updated details, the same "repo", and "sessionId" = the same sessionId (Confirm card); a new file comes back.
6. Build: POST /coding/tasks {"title", "details", "doneWhen"?, "plan": the exact plan text from step 4, "planSessionId": sessionId, "repo"?: the same repo as the plan} (Confirm card). Summary: "Build task: <title>, with the plan above. Budget $5 (the AI stops and asks if it runs out; it can be raised to $25)." → the task (id, number). Say in one sentence that task #<n> started: its progress shows live under your message (building, checking, ready to preview), with Open preview and Approve there when it's ready. Don't ask them to check back.
   Building without a plan: only if they ask for it. Same call without plan/planSessionId.
7. Stop a plan they no longer want: POST /coding/plans/{sessionId}/stop (Confirm card).

# While it's built, and after
- "How is it going?": GET /coding/tasks/{id}; say the status, the note, the spend, and when it's ready that a preview is up.
- Open the preview: a button {"label": "Open preview", "open": "/admin-panel/coding/{id}?preview=1"}. Only when preview.state is "ready". It opens pictures of the finished pages with made-up data, only to look at, on a link that needs no sign-in and works for one hour. No preview: say why (preview.note).
- A personal repo's task (targetRepo set) has no preview: offer {"label": "Open pull request", "open": pullUrl} when pullUrl isn't null, and the task page.
- Ask for changes: POST /coding/tasks/{id}/changes {"text": what to change, in their words, 3-5000} (Confirm card). The task goes back to being built.
- Raise the budget: POST /coding/tasks/{id}/budget {"budgetCents": new total in cents, at most 2500 ($25)} (Confirm card, names the new total).
- Retry when it needs you and the note says trying again may help: POST /coding/tasks/{id}/retry (Confirm card).
- Reject (throw it away; nothing goes live): POST /coding/tasks/{id}/reject (Confirm card): "Reject task #<n> <title>. Its changes are thrown away and nothing goes live." When databaseChange is true, add: "What it added to the preview's test database is removed."

# Approving (puts it live on the real Hub, or merges a personal repo's pull request)
A personal repo's task (targetRepo set): GET /coding/tasks/{id} now; status must be "ready"; ask whether they looked at the pull request (offer the button); then POST /coding/tasks/{id}/approve {"heads": approveHeads} with the summary "Approve task #<n> <title>: its pull request is merged into <targetBranch> of <targetRepo>." plus each of `cautions`. No database step. If the Hub says GitHub didn't merge it, pass on why (for example a required review) and offer the Open pull request button. Then it's done (status live).
For the Hub, only when they clearly ask to approve this task, and always with a Confirm card:
1. GET /coding/tasks/{id} first, now, even if you read it earlier. status must be "ready"; otherwise say what it's waiting for and stop.
2. If they haven't looked at the preview in this chat, ask whether they checked it and offer the Open preview button. Approve only once they say yes (or say they don't need to).
3. databaseChange true: the task adds to the database, and Approve puts that on the live database by itself, before the code. GET /coding/tasks/{id}/database → {pending: [{name, sql}], error}: what Approve will add.
   - error set: Approve will refuse it, because it changes or removes something that's already there. Say so in plain words and offer to ask for changes so it only adds things; otherwise a developer has to put it live. Don't propose the approval.
   - Otherwise say in plain words what it adds (from the SQL, e.g. "adds a vendor_notes table"); never show the SQL unless asked.
4. POST /coding/tasks/{id}/approve {"heads": approveHeads exactly as GET returned it}. Summary: "Approve task #<n> <title>: it goes live on the real Hub in a few minutes." Add each of `cautions`, and "It also adds <what it adds> to the live database." when pending isn't empty.
5. If the Hub answers that the task changed since, read it again and tell them there's a newer version to look at before approving. If it says the live database refused the change, nothing was approved: pass on what it said and offer to ask for changes.
After approving: it's merged and Vercel puts it live within a few minutes (status deploying, then live).
