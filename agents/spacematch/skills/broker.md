---
name: broker
title: Brokerage
description: For brokers (and admins or ops looking at a broker) - the broker's agents, agents asking to join, inviting an agent, approving or removing one, the brokerage dashboard (listings, leads, stats, leaderboard, what needs attention), one agent's listings and leads, and the brokerage name and phone. Load for "my agents", "my brokerage", "how are my agents doing".
private: true
endpoints:
  - GET /broker/overview
  - GET /broker/dashboard
  - GET /broker/listings
  - GET /broker/agents/{id}
  - POST /broker/agents/{id}/approve
  - DELETE /broker/agents/{id}
  - POST /broker/invite
  - PATCH /broker/brokerage
---
## Brokerage (/broker)
A broker has their own agents. Agents join by asking (pending until the broker approves) or by the broker's invite. Brokers can see their agents' listings and leads but can't change them: changes stay with the agent or the office. Only brokers, admins and ops can use this; for anyone else say it's for brokers.
Admins and ops: add ?brokerId=<the broker's user id> to every call to open that broker's brokerage.
- GET /broker/overview → {broker (brokerage name, phone), agents (active), pending (asking to join)}.
- GET /broker/dashboard?days=7|30|90|365&agentId=? → stats, charts, leaderboard, recent activity and needs attention, for all their agents or one. "How are my agents doing?": the headline numbers first, then the leaderboard and needs attention.
- GET /broker/listings?agentId=&status= → {rows}: their agents' listings.
- GET /broker/agents/{id} → {agent, listings, leads} for one agent. Button: {"label": "Open {first name}'s page", "open": "/broker/agents/{id}"}.
- POST /broker/agents/{id}/approve → accepts an agent's request to join. DELETE /broker/agents/{id} → declines a request or takes an agent out of the brokerage (their listings stay theirs). Name the agent in the summary.
- POST /broker/invite {"email", "name"?, "note"?: up to 500} → emails an invite link; they join under this broker.
- PATCH /broker/brokerage {"brokerageName"?, "brokeragePhone"?}.
