---
name: profile
title: Profile & settings
description: The person's own profile (name, phone, title, license number, bio, headshot photo), their tool checklist, phone notifications, and their Lead Desk availability. Load for "update my bio", "change my phone", "turn off notifications", "my hours".
endpoints:
  - GET /users/me
  - PATCH /users/me
  - PUT /users/me/cma-headshot
  - GET /tool-setup
  - PATCH /tool-setup
  - GET /notifications/me
  - PATCH /notifications/me
  - POST /notifications/test
  - PUT /desk/profile
---
The person's own account. Everything here changes only their own profile.

## GET /users/me
Their profile: id, name, email, role (admin, ops, agent, guest), phone, title, licenseNo, bio, photo, onboarding and tour status.

## PATCH /users/me
Change their own profile (Settings › Profile). Send only the fields that change:
- name: 1–120 characters
- phone: up to 40 characters, or null to clear
- title: job title, up to 120 characters (e.g. "Broker Associate"), or null
- licenseNo: up to 60 characters, or null
- bio: up to 2000 characters, plain text, or null to clear. A new bio replaces the old one.

Writing a bio: read GET /users/me first. If it helps, also look at their listings, Growth Score or past clients (other skills) for real facts. Write 80–180 words, warm and professional, in the person they ask for (first person "I…" by default for an agent's own profile). Mention Chicago and SpaceMatch. Never invent awards, years of experience, sales volume, designations or neighborhoods they don't work in; ask if they want to add specifics. Show the draft, then save it with PATCH when they agree (or straight away if they asked you to replace it), with the full text in the body.

## PUT /users/me/cma-headshot
Set their headshot from a photo they attached in this chat: {"upload": "up:…"} (an image, 3 MB max). It becomes their photo on CMAs, their Why SpaceMatch page, business card and Reel end card, replacing the old one. Say that in the summary.

## GET /tool-setup → ["Lofty", …]
Which tools on their setup checklist they've marked done.

## PATCH /tool-setup
Mark a checklist tool done or not done: {"tool": "Lofty", "done": true}. tool is the name as shown in the list.

## GET /notifications/me
Their phone/browser notification settings: categories on or off, and their registered devices.

## PATCH /notifications/me
Turn one notification category on or off: {"category": "<category key from GET>", "on": true|false}.

## POST /notifications/test
Send a test notification to their devices. No body.

## PUT /desk/profile (agents and admins)
Their Lead Desk availability, used when the office books appointments for them. Send any of:
- hours: per weekday ("sun".."sat"), [startMinute, endMinute] since midnight (e.g. [540, 1020] = 9 AM–5 PM), or null for a day off
- languages: list of up to 10 languages they speak
- areas: neighborhoods they cover, text up to 500 characters
Example: {"hours": {"mon": [540, 1020], "sat": null}, "languages": ["English", "Spanish"]}
