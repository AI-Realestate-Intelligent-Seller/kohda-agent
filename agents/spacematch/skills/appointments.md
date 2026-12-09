---
name: appointments
title: Appointments
description: The agent's Lead Desk appointments booked by the office - list them, accept or decline, and log how each went (met, signed, rescheduled, no show, not a fit).
endpoints:
  - GET /desk/appointments
  - POST /desk/appointments/{id}/respond
  - POST /desk/appointments/{id}/outcome
---
The office (Lead Desk) books appointments with leads for agents. The agent accepts or declines each, then logs the outcome after it happens.

- GET /desk/appointments → their appointments: id, lead name and contact, type (listing, phone, video, office, showing), start time and length, location, status, outcome.
- POST /desk/appointments/{id}/respond: {"action": "accept"|"decline", "reason"?: up to 300 (say why when declining)}.
- POST /desk/appointments/{id}/outcome: {"outcome": "met"|"signed"|"rescheduled"|"no_show"|"not_fit", "note"?: up to 1000}.
Booking or moving appointments is done by the office on the Lead Desk.
