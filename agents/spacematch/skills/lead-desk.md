---
name: lead-desk
title: Lead Desk
description: Staff only. The Lead Desk board - leads the office is booking for agents, adding and editing leads, booking appointments with an agent, outcomes, closing or reopening leads, and agents' availability.
staff_only: true
endpoints:
  - GET /desk/board
  - POST /desk/leads
  - PATCH /desk/leads/{id}
  - POST /desk/leads/{id}/book
  - POST /desk/leads/{id}/outcome
  - POST /desk/leads/{id}/state
  - PUT /desk/agents/{email}
---
- GET /desk/board → leads by stage, agents with their availability, appointments.
- POST /desk/leads and PATCH /desk/leads/{id} (whole lead): {"source": where it came from, "leadType": "seller"|"buyer"|"both"|"renter"|"landlord", "name", "phone"?, "email"?, "language"?, "rating"?, "notes"?: up to 3000, "rawText"?, "details": {} (extra fields as text)}.
- POST /desk/leads/{id}/book: {"agentEmail", "apptStart": start time in milliseconds since 1970 (UTC; convert from Chicago time carefully), "apptMinutes": 15–240, "apptKind": "listing"|"phone"|"video"|"office"|"showing", "apptLocation"?}. The agent gets notified and must accept. Check the agent's hours and existing appointments on the board first.
- POST /desk/leads/{id}/outcome: {"outcome": "met"|"signed"|"rescheduled"|"no_show"|"not_fit", "note"?}.
- POST /desk/leads/{id}/state: {"action": "cancel"|"close"|"reopen"|"remove", "reason"?}.
- PUT /desk/agents/{email}: an agent's availability {"hours"?: per weekday [startMinute, endMinute] or null, "languages"?, "areas"?, "active"?: bool}.
