---
name: clients
title: Past clients & open houses
description: Past clients (closings, contact details, the yearly touch plan) and open houses (schedule one, host or drop hosting, remove).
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
- DELETE /open-houses/{id}.
