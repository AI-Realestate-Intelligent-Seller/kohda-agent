---
name: connectors
title: App connections
description: The person's connected apps - Google Drive (videos), dotloop (transactions), Follow Up Boss (CRM copy of Hub leads), Gmail for seller emails, and Stripe card payments (staff). Check what's connected, start a connection, turn sync on or off, sync now, disconnect, read dotloop loops.
endpoints:
  - GET /drive/me
  - GET /drive/status
  - GET /drive/videos
  - POST /drive/disconnect
  - GET /dotloop/me
  - GET /dotloop/connect
  - PATCH /dotloop/me
  - DELETE /dotloop/me
  - POST /dotloop/sync
  - GET /dotloop/loops
  - GET /fub/me
  - PATCH /fub/me
  - DELETE /fub/me
  - GET /google-mail
  - GET /card-payments/info
---
All connections are managed on App connections (/profile?app=connections). Signing in to another service (Google, dotloop) and pasting API keys (Follow Up Boss) happen there, in the person's own browser: never ask for a key or password in the chat. You can check status, start a connection by giving them the link, switch sync on or off, sync now, and disconnect (with Confirm).

Lofty is connected by the office for everyone and is read-only in the Hub; there is nothing to connect.

## Google Drive (Agent Videos)
- GET /drive/me → {configured, connected, googleEmail}: whether their own Google account is connected.
- GET /drive/status → their Agent Videos folder status.
- GET /drive/videos → {folderUrl, files: [{name, mimeType, size, createdAt, webViewLink}]}: videos in their Drive folder.
- To connect: send them to /profile?app=google-drive and tell them to tap Connect Google Drive and approve with Google.
- POST /drive/disconnect {"kind": "agent"} → disconnects their Google account (their folder and files stay in Drive). "owner" is the office's own Drive account: admins only, and only when they explicitly ask.

## dotloop (read-only transactions)
- GET /dotloop/me → their connection: enabled, accountLabel, profileName, connectedAt, loopCount, lastSyncAt, syncing, lastError, needsReconnect. null/404-style answer = not connected.
- GET /dotloop/connect → {url}: the dotloop approval page. Give them the link to open (it returns to the Hub when done), or send them to /profile?app=dotloop.
- PATCH /dotloop/me {"enabled": true|false} → turn syncing on or off.
- POST /dotloop/sync → sync their loops now (takes a minute; check GET /dotloop/me after).
- DELETE /dotloop/me → disconnect dotloop and remove the copied loops.
- GET /dotloop/loops → their synced loops (transactions): name, status, address, dates. Staff can add ?agent=<email> for one agent or ?all=1 for everyone.

## Follow Up Boss (copies Hub leads into their FUB)
- GET /fub/me → whether connected, enabled, last copy and errors.
- To connect: they paste their own FUB API key at /profile?app=follow-up-boss. Never take the key in the chat.
- PATCH /fub/me {"enabled": true|false} → pause or resume copying leads.
- DELETE /fub/me → disconnect (removes the saved key).

## Gmail for seller emails
- GET /google-mail → {configured, email}: the Gmail account their weekly seller emails are sent from (email null = not connected). Connecting is done from a listing's page in the app.

## Card payments (Stripe), staff
- GET /card-payments/info → whether Stripe is connected, test or live mode, who pays the card fee. Connecting Stripe (secret key) is done in Settings › Card payments, never in the chat.
