---
name: new-leads
title: New Leads
description: Staff only. The New Leads tracker from Lofty - the board, leads needing a call now, logging calls, marking handled, sending a lead to the Lead Desk, ordering a CMA for a seller lead, syncing.
staff_only: true
endpoints:
  - GET /new-leads/board
  - GET /new-leads/home-count
  - GET /new-leads/needs-now
  - POST /new-leads/sync
  - POST /new-leads/{id}/call
  - POST /new-leads/{id}/handled
  - POST /new-leads/{id}/desk
  - POST /new-leads/{id}/cma
---
New leads come from Lofty (read-only); the board tracks who has been called and what happened.
- GET /new-leads/board → leads with source, type, agent, calls logged, handled state. GET /new-leads/needs-now → leads waiting for a first call. GET /new-leads/home-count → the count.
- POST /new-leads/sync → pull new leads from Lofty now.
- POST /new-leads/{id}/call: {"result": "Talked"|"Left voicemail"|"No answer"|"Wrong number"|"Booked an appointment", "note"?: up to 1000}.
- POST /new-leads/{id}/handled: {"handled": "done"|"not_lead"|""} ("" = not handled again).
- POST /new-leads/{id}/desk → send the lead to the Lead Desk to book an appointment. No body.
- POST /new-leads/{id}/cma → order a CMA for a seller lead's address. No body.
