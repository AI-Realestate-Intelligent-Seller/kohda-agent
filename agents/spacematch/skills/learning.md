---
name: learning
title: Learning & Growth Score
description: Academy (9 training tracks with modules, short videos, quizzes and sign-offs, including First Paycheck (30 days) and the 25 Devonshire case study), the 90-day plan (this week's tasks, what's next, asking the office for help, the Monday email; staff help agents with their plan), and the Growth Score card (their marketing score, what to improve, rechecks); staff see the team's progress.
endpoints:
  - GET /learning/academy
  - PUT /learning/academy/modules/{moduleId}
  - POST /learning/academy/quiz/{trackId}
  - GET /learning/academy/team
  - PUT /learning/academy/certify
  - GET /learning/academy/files
  - GET /learning/academy/videos/{video}
  - GET /learning/growth/plan
  - PUT /learning/growth/items/{itemId}
  - PUT /learning/growth/level
  - GET /learning/growth/team
  - POST /learning/growth/help
  - DELETE /learning/growth/help/{itemId}
  - GET /learning/growth/help
  - POST /learning/growth/help/done
  - PUT /learning/growth/help-items/{itemId}
  - PUT /learning/growth/mail
  - POST /learning/growth/mail/test
  - GET /growth-score/card
  - GET /growth-score/team
  - PUT /growth-score/profile
  - POST /growth-score/recheck
  - POST /growth-score/gbp-invited
  - POST /growth-score/staff
---
## Academy (/training)
9 tracks, in order (trackId in brackets): 1 First Paycheck: 30 Days [paycheck] (start here if they need a deal this month), 2 SpaceMatch OS [start], 3 Lead Engine [leads], 4 Listing System [listings], 5 Case Study: How We Won 25 Devonshire [devonshire] (a real $1.7M listing win, step by step), 6 Buyer System [buyers], 7 Our Edge: Business, Commercial & Leasing [edge], 8 Content, Ads & AI [marketing], 9 Run It Like a Business [numbers]. Each track has modules (playbooks, Hub tasks, files), a role-play drill and a 5-question check; a team lead signs it off.
- GET /learning/academy → tracks, modules done, quiz results.
- PUT /learning/academy/modules/{moduleId}: {"done": true|false}. A playbook in two tracks counts once.
- POST /learning/academy/quiz/{trackId}: {"answers": [chosen option index per question]} → only when they tell you their answers.
- Staff: GET /learning/academy/team; PUT /learning/academy/certify {"email", "trackId", "on": bool}.
- Files: GET /learning/academy/files → download links for the private PDFs (the pay-at-closing lead sources list, the Devonshire case study, business-building sheets). Each link works for an hour; null = not uploaded yet. They're for the team only: never paste them in a shared channel.
- Videos: 16 playbooks have a 1-minute video ("Training videos" on /training and /playbooks). To show one, give a button to its playbook page: {"label": "Watch the video", "open": "/playbooks/{playbookId}#video"} (e.g. speed-to-lead, open-house, objections, first-paycheck, home-value-calls, cma-first, leasing, buyer-consultation, offers-illinois, dev-story…). GET /learning/academy/videos/vid-{playbookId} → {url} only says whether it's uploaded (url null = not yet); don't paste that link.

## 90-day plan (/growth)
45 minutes a day for 12 weeks. Each week has a few tasks (most with a button to the right Hub tool, some with a script to copy), an "Every day" habit and a milestone. Some tasks tick themselves when the Hub sees them done (review requests sent, area picked, YouTube or Zillow found, an open house hosted).
- GET /learning/growth/plan (staff: ?agent=<email> for an agent's plan) → "summary": {day, week, weekTitle, tasksDone, total, thisWeek: [{id, text, done, checkedByHub?, progress?, button?: {label, to}, script?}], milestone, next: {id, text, week, button?}, earlierOpen: [{id, text, week}]}; "helpOpen" (tasks they've asked help with), "helpContact" (who answers), "mailOn".
  - "What's on my plan?", "what should I do today?": lead with **day X of 90, week N: weekTitle**, then the open tasks of this week and the next one. Give the next task's button as show_buttons {"label": button.label, "open": button.to} and {"label": "Open my plan", "open": "/growth"}. Task texts use **bold**: keep it.
  - A task that's checkedByHub is done because the Hub saw it: they can't untick it.
- PUT /learning/growth/items/{itemId} {"done": bool} → ticks their own task.
- PUT /learning/growth/level {"level": 1-10} → the older level picker (rarely needed).
- Asking for help: POST /learning/growth/help {"itemId": a task id, or "week-N" for the whole week} → emails and notifies the office (helpContact) to reach out → {already}. DELETE /learning/growth/help/{itemId} → cancels it. Say who will reach out.
- Monday email (this week's plan, every Monday morning): PUT /learning/growth/mail {"on": bool}.
- Printable week: {"label": "Print this week", "open": "/growth/print?week=N"}.

### Staff
- GET /learning/growth/team → every agent's day, week and tasks done.
- GET /learning/growth/help → {open: [{id, agentEmail, agentName, phone, itemText, createdAt}], done: recent}. "Who asked for help?": list the open ones, oldest first, with the phone to call.
- POST /learning/growth/help/done {"agentEmail", "id"} → marks a request handled.
- Help mode: PUT /learning/growth/help-items/{itemId} {"agentEmail", "done": bool} → ticks a task on the agent's plan, shown as "Done by <staff name>"; it also closes their open help request for that task. Name the agent in the summary.
- POST /learning/growth/mail/test {"agentEmail"?} → sends the person asking a sample Monday email (for that agent's plan).
- Open an agent's plan: {"label": "Open {first name}'s plan", "open": "/growth?agent={email}"}; print it: /growth/print?agent={email}.

## Growth Score
- GET /growth-score/card → their score, the parts it's made of and what would raise it (staff: ?agentEmail= for an agent). GET /growth-score/team (staff) → everyone's.
- PUT /growth-score/profile: any of {"niche"?: up to 400, "instagram"?, "youtube"?, "links"?: {name: url}, "zillowReviews"?: number}.
- POST /growth-score/recheck {"agentEmail"?} → re-score now (once per 10 minutes).
- POST /growth-score/gbp-invited → they've added the team as a Manager on their Google Business Profile (only when they say they did).
- Staff: POST /growth-score/staff {"agentEmail", "gbpLocation"?, "zillowVerified"?: bool}.
