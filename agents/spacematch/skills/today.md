---
name: today
title: Today
description: The agent's day - Lofty "Today" card (tasks, appointments, new leads, follow-ups due today), refreshing it, and the counts on the home page (Needs you now). Load for "what's on today", "my tasks", "anything urgent".
endpoints:
  - GET /today
  - POST /today/refresh
  - GET /desk/home-counts
---
Lofty is read-only: tasks are completed in Lofty itself, not here.

## GET /today
Their Lofty Today card: tasks, appointments, new leads and follow-ups due today, and when it was last refreshed. Staff can view an agent's card with ?agentName=<the agent's name as in Lofty>.

## POST /today/refresh
Rebuild the Today card from Lofty now (skipped if refreshed in the last 10 minutes). Body {} (staff: {"agentName": "…"}).

## GET /desk/home-counts
The home page counts: Lead Desk appointments waiting for them, inbox items, and other "Needs you now" numbers.
