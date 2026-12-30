---
name: clients
title: Past clients, hot sheet & open houses
description: Past clients of the day from Lofty (birthdays, anniversaries, check-ins), the daily hot sheet (yesterday's MLS changes in their areas and which of their buyers fit), past clients they added (closings, contact details, the yearly touch plan) and open houses (schedule one, host or drop hosting, remove, guest sign-in with a QR code and the live guest list).
endpoints:
  - GET /daily-clients
  - PUT /daily-clients/{leadId}/done
  - GET /hot-sheet
  - POST /hot-sheet/postcards
  - GET /past-clients
  - POST /past-clients
  - PUT /past-clients/{id}
  - DELETE /past-clients/{id}
  - PUT /past-clients/{id}/touches
  - GET /open-houses
  - POST /open-houses
  - PUT /open-houses/{id}/host
  - DELETE /open-houses/{id}
  - GET /open-houses/{id}/signin
  - POST /open-houses/{id}/signin
---
## Past clients of the day (/past-clients/today)
- GET /daily-clients → up to 3 past clients read from Lofty this morning: {day, stale, error, past: [{leadId, name, why, text, done}]}. "Who should I check in with today?": give the name, why and the text. stale true = say which day it is from. Staff may add ?agentEmail=.
- PUT /daily-clients/{leadId}/done: {"done": true|false} → ticks it off in the Hub only. Lofty is never changed.
- Nothing is sent to these clients. The person copies the text and sends it.

## Daily hot sheet (/hot-sheet)
- GET /hot-sheet → {connected, areas, sheet: {day, covers, stale, rows: [{key, street, city, kind: "new"|"price"|"back"|"off", price, oldPrice, beds, baths, buyers: [{name, text}]}]}, buyers}. rows are only their areas; buyers on a row are their Lofty buyers who fit it.
- connected false = the MLS feed isn't connected yet: say so, and never make up listings. No areas: they pick up to 3 on the page.
- POST /hot-sheet/postcards: {"day": sheet.day, "key": the row's key, "city", "state", "zip"} → a draft postcard to the owner of an "off" home. Nothing is mailed or charged; they finish it in Postcards (/mailers?open=<campaignId>).

## Past clients they added (/past-clients)
- GET /past-clients → their past clients with closing date, side, and the touch plan (which touches are due or done).
- POST /past-clients: {"name": letters, 2–80, "closedOn": "YYYY-MM-DD", "side": "buyer"|"seller"|"renter"|"landlord", "phone"?, "email"?, "address"?: up to 160}.
- PUT /past-clients/{id}: the same fields, all of them (read first and keep the rest).
- DELETE /past-clients/{id}.
- PUT /past-clients/{id}/touches: {"key": "<touch key from GET>", "done": true|false} → tick a touch done.

## Open houses (/open-houses)
- GET /open-houses → from today on: date, time, address or listing, host.
- POST /open-houses: {"listingId"? or "address"?: one of them, "date": "YYYY-MM-DD" (today or later), "start": "HH:MM", "end": "HH:MM" (24-hour, after start), "hostMe": true if they host it, "notes"?: up to 300}.
- PUT /open-houses/{id}/host: {"claim": true} to host it, false to drop hosting.
- Guest sign-in (the host, the listing agent or the office): guests scan the event's QR code at the door (or type on the agent's phone or tablet) and sign in; each gets a 3-digit check code that matches the live list.
  - POST /open-houses/{id}/signin → turns sign-in on for that event (the same QR every time, so a printed one keeps working) and returns the guest list. Runs once per event; say the QR is on the sign-in page.
  - GET /open-houses/{id}/signin → {allowed, slot, guests: [{name, phone, email, code, at, withAgent}]}. allowed false = they're not the host, listing agent or office. "Who came to my open house?": count and names first; phones and emails only in a private chat or DM.
  - Button: {"label": "Open guest sign-in", "open": "/open-houses/{id}/signin"} (the QR, kiosk mode and the live list).
- DELETE /open-houses/{id}.
