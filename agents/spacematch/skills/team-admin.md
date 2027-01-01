---
name: team-admin
title: Team & admin
description: Staff only. Team roster (add or edit agents, remove or restore), agent logins and password-reset links, adoption, Hub users and roles, invitations, phone notifications to the team, card payment list, dotloop connections, sign-in domains.
staff_only: true
endpoints:
  - GET /team/roster
  - POST /team/roster
  - POST /team/roster/{email}/remove
  - POST /team/roster/{email}/restore
  - POST /team/roster/{email}/folder
  - PUT /team/roster/{email}/photo
  - GET /team/logins
  - POST /team/logins/{email}/reset
  - GET /team/adoption
  - GET /users
  - PATCH /users/{id}
  - GET /users/invitations
  - POST /users/invitations
  - POST /users/invitations/{email}/resend
  - DELETE /users/invitations/{email}
  - GET /notifications/overview
  - POST /notifications/send
  - GET /card-payments/payments
  - GET /dotloop/connections
  - GET /settings/login-domains
  - PUT /settings/login-domains
  - GET /ad-orders/config
  - PUT /ad-orders/pricing
  - PATCH /card-payments/fee
---
Most of these are for admins and ops; some are admins only (the Hub refuses otherwise). Deleting a user permanently and "View as" are done in the Admin panel, not here.

## Roster and logins
- GET /team/roster → agents with contact details, status and folder.
- POST /team/roster: {"email", "name", "phone", "title"?, "lic"?, "mredId"?: their MRED agent ID, "bio"?: up to 4000, "isNew": true for a new agent, false to edit}. Editing sends the whole record: read it first.
- POST /team/roster/{email}/remove | /restore | /folder (retry creating their Drive folder). No body.
- PUT /team/roster/{email}/photo: {"upload": "up:…"} → sets an agent's roster photo from a JPEG attached in this chat (3 MB max). Name the agent in the summary.
- GET /team/logins → sign-in status per agent. POST /team/logins/{email}/reset → emails them a link to set a new password.
- GET /team/adoption?week= → who uses which parts of the Hub.

## Users and invitations (admins)
- GET /users?role=admin|ops|agent|guest&status=active|removed.
- PATCH /users/{id}: any of {"role", "status": "active"|"removed", "name", "phone", "title", "licenseNo", "bio", "driveFolderId"}. Changing a role or removing someone: say exactly that in the summary.
- GET /users/invitations; POST /users/invitations {"email", "role"?: default guest, "name"?, "note"?}; POST /users/invitations/{email}/resend; DELETE /users/invitations/{email}.

## Notifications to the team
- GET /notifications/overview → who has notifications on.
- POST /notifications/send: {"to": "everyone"|"role:admin"|"role:ops"|"role:agent"|one email, "title": up to 90, "body": up to 180, "url"?: a Hub page like /listings}. It goes to phones right away: say who will get it in the summary.

## Other
- GET /card-payments/payments → card payments. GET /dotloop/connections → which agents connected dotloop.
- GET /settings/login-domains → {domains}: email domains allowed to sign up. PUT /settings/login-domains (admins) {"domains": [...]}: the full list, so read it first and add or remove one.

## Prices and fees (admins)
- PUT /ad-orders/pricing → the ad package prices. Read GET /ad-orders/config first and send the whole set: {"tiers": [{"key", "spend", "fee"}] (1 to 3, keys as in config), "ohSpend", "ohFee", "closingSurcharge"}, in the same units config shows. Name the old and new prices in the summary.
- PATCH /card-payments/fee: {"feeMode": "agent" (the agent pays the card fee) | "absorb" (the brokerage pays it)}. Only the payment confirmers can change this.
