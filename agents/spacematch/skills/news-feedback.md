---
name: news-feedback
title: News & feedback
description: Team announcements (read; staff post and pin), and Hub feedback - ideas and bug reports, "Me too" votes, and staff decisions. (An admin who wants the Hub changed now uses coding-desk instead.)
endpoints:
  - GET /announcements
  - POST /announcements
  - PATCH /announcements/{id}/pin
  - DELETE /announcements/{id}
  - GET /feedback
  - POST /feedback
  - POST /feedback/screenshots
  - POST /feedback/{id}/vote
  - POST /feedback/{id}/decision
  - DELETE /feedback/{id}
---
## Announcements (News, /announcements)
- GET /announcements → posts, newest first, pinned on top.
- POST /announcements (admins/ops): {"title"?: up to 140, "body": 1–4000 characters, "link"?: https link, "pinned": false, "notify": true}. notify sends a phone notification to the whole team: say so in the summary.
- PATCH /announcements/{id}/pin (admins/ops): {"pinned": true|false}
- DELETE /announcements/{id}: the author or staff.

## Feedback (/feedback)
- GET /feedback → everyone's feedback with status, votes and staff notes.
- POST /feedback: {"kind": "fix"|"improve"|"addon", "area": one of the areas below, "title": 4–120 characters, "details"?: up to 3000, "blocking"?: true if it stops their work, "shotKey"?: a screenshot key}.
- A screenshot they attached in this chat: first POST /feedback/screenshots {"upload": "up:…"} (an image, 4 MB max) → {key}, then send that key as "shotKey" with the POST /feedback. Storing the screenshot runs at once (no Confirm); the feedback item itself is confirmed.
  Areas (exactly): "Home & Today", "CMA requests", "Forms & Inbox", "Listings & seller page", "Ads & analytics", "Vendors", "Templates, decks & playbooks", "Help requests & support", "Growth Playbook", "Sign-in, phone app & speed", "Something not in the Hub yet".
- POST /feedback/{id}/vote → toggles their "Me too". No body.
- POST /feedback/{id}/decision (admins): {"status": "approved"|"building"|"shipped"|"later"|"declined"|"reviewed", "note"?: up to 1000, "category"?: "bug"|"ease"|"feature"|"integration"|…}
- DELETE /feedback/{id}: their own item, or admins.
