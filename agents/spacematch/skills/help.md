---
name: help
title: Help requests
description: Get help from the office or support team - send a request, see their requests and replies; for people who handle requests, update status, reply, reassign; WhatsApp numbers for alerts.
endpoints:
  - GET /help-requests
  - POST /help-requests
  - PATCH /help-requests/{id}/status
  - PATCH /help-requests/{id}/assignee
  - GET /help-requests/whatsapp
  - PUT /help-requests/whatsapp/{email}
---
- GET /help-requests → requests they sent, and those sent to them; plus `support`: the people who can be asked (name, email, what they help with).
- POST /help-requests: {"toEmail": a support person's email from `support`, "topic": short, up to 80 (e.g. "Lofty login", "Listing photos"), "details"?: up to 2000, in their words, "urgency": "now"|"today"|"week"}.
- PATCH /help-requests/{id}/status (the person handling it): {"status": "new"|"in_progress"|"waiting"|"done", "reply"?: note to the asker, up to 1000}.
- PATCH /help-requests/{id}/assignee (admins/ops): {"toEmail": "…"} → hand it to someone else on support.
- GET /help-requests/whatsapp → WhatsApp numbers saved for alerts ({email: digits}).
- PUT /help-requests/whatsapp/{email}: {"phone": "…"} → their own number (admins can set anyone's); "" clears it.
