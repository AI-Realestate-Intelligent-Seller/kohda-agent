---
name: calendar
title: Google Calendar
description: The person's own Google Calendar - connect it (a one-time link that works from Slack too), see what's on their day or week, find free time, add an event, and copy their Hub appointments and open houses into it.
private: true
endpoints:
  - GET /calendar/me
  - GET /calendar/events
  - POST /calendar/events
  - PATCH /calendar/me
  - POST /calendar/sync
  - POST /connect-links
---
Each person connects their own Google Calendar once, in the Hub or from Slack: it's the same connection everywhere.

# Connecting
- GET /calendar/me → {configured, connection: {googleEmail, syncHub, lastSyncAt, lastError} | null}.
- configured false: Google sign-in isn't set up on the Hub yet; say so and stop.
- Already connected: say which Google account. With lastError, say what it says and offer a new link.
- Otherwise POST /connect-links {"app": "google-calendar"} → {url, expiresInMinutes}. show_buttons {"label": "Connect Google Calendar", "open": url}. Say it opens Google's sign-in, works once for 15 minutes, and that they come back here when done (in Slack, a "connected" note follows). Never ask for a password. In a shared Slack channel the Hub refuses: ask them to DM you.

# Reading
- GET /calendar/events?from=<ISO>&to=<ISO> (with offset, e.g. 2026-12-18T00:00:00-06:00; at most 62 days; default the next 7 days) → {events: [{title, start, end, allDay, location, notes, fromHub, link}]}.
- "What's on my day": that day from 00:00 to 24:00 in their time zone. Answer as a short list, times like "9:30–10:30am", all-day events first. fromHub = copied from the Hub (an appointment or open house).
- Free time: read the day(s), then give the gaps between events within 8am–7pm unless they say otherwise.
- 409 calendar_not_connected: offer the Connect button (above).

# Adding an event
POST /calendar/events {"title", "start", "end" (ISO with offset), "location"?, "notes"?} (Confirm card). Summary: "Add <title> to your Google Calendar, <day>, <start>–<end>." Ask for the time if it isn't clear; one hour by default. It never invites anyone.

# Hub items in the calendar
- With syncHub on, their booked and accepted Lead Desk appointments and the open houses they host are copied into their calendar every 15 minutes and kept up to date (changes rewritten, cancelled ones removed).
- Turn it on or off: PATCH /calendar/me {"syncHub": true|false} (Confirm card). Copy now: POST /calendar/sync → {added, updated, removed}.
- Disconnecting is done on Settings › App connections (button {"label": "App connections", "open": "/settings?app=google-calendar"}).
