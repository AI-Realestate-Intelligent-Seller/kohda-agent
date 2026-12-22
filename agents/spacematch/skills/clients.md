---
name: clients
title: Past clients & open houses
description: Past clients (closings, contact details, the yearly touch plan) and open houses (schedule one, host or drop hosting, remove, guest sign-in with a QR code and the live guest list).
endpoints:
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
## Past clients (/past-clients)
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
