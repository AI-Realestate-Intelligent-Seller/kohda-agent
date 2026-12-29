---
name: connectors
title: App connections
description: The person's connected apps - Google Drive (videos), Google Calendar (see the calendar skill), dotloop (transactions), Follow Up Boss (CRM copy of Hub leads), reZEN (Real Brokerage, their own account), Gmail for seller emails, and Stripe card payments (staff), and an admin's own GitHub (for Coding desk tasks in their repositories). Check what's connected, start a connection, turn sync on or off, sync now, disconnect, read dotloop loops.
endpoints:
  - GET /drive/me
  - POST /connect-links
  - GET /drive/status
  - GET /drive/videos
  - POST /drive/from-upload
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
  - GET /rezen/me
  - DELETE /rezen/me
  - GET /google-mail
  - GET /listings/pick
  - GET /card-payments/info
  - GET /github
  - GET /github/reach
  - DELETE /github
---
All connections are managed on App connections (/settings?app=connections). Signing in to another service (Google, dotloop) and pasting API keys (Follow Up Boss, reZEN) happen there, in the person's own browser: never ask for a key or password in the chat. You can check status, start a connection by giving them the link, switch sync on or off, sync now, and disconnect (with Confirm).

Lofty is connected by the office for everyone and is read-only in the Hub; there is nothing to connect.

## Google Drive (Agent Videos)
- GET /drive/me → {configured, connected, googleEmail}: whether their own Google account is connected.
- GET /drive/status → their Agent Videos folder status.
- GET /drive/videos → {folderUrl, files: [{name, mimeType, size, createdAt, webViewLink}]}: videos in their Drive folder.
- POST /drive/from-upload: {"upload": "up:…" (a video attached in this chat), "note"?: up to 500 characters, "as"?: an agent's email (staff only, to file it in that agent's folder)} → {queued, name}: copies the video into their Agent Videos folder in the background (a few minutes for big files). Their own Google account doesn't need to be connected for this.
- Connecting their Google Drive (GET /drive/me first): if configured is false, Google sign-in isn't set up yet, so say so. If already connected, say which Google account. Otherwise POST /connect-links {"app": "google-drive"} → {url}, then show_buttons with {"label": "Connect Google Drive", "open": url}: a one-time link (15 minutes) that opens Google's sign-in, also from Slack and without signing in to the Hub. The connection is theirs everywhere (Hub and Slack). In a shared Slack channel the Hub refuses the link: ask them to DM you. The Hub can only open files they pick or that it created, never their whole Drive.
- Once connected, the paperclip in this chat has "From Google Drive": files they pick there arrive as attached files (up:… ids, up to 1 GB each, Google Docs as PDF and Sheets as CSV) and work everywhere attachments do.
- POST /drive/disconnect {"kind": "agent"} → disconnects their Google account (their folder and files stay in Drive). "owner" is the office's own Drive account: admins only, and only when they explicitly ask.

## dotloop (read-only transactions)
- GET /dotloop/me → their connection: enabled, accountLabel, profileName, connectedAt, loopCount, lastSyncAt, syncing, lastError, needsReconnect. null/404-style answer = not connected.
- GET /dotloop/connect → {url}: the dotloop approval page. Give them the link to open (it returns to the Hub when done), or send them to /settings?app=dotloop.
- PATCH /dotloop/me {"enabled": true|false} → turn syncing on or off.
- POST /dotloop/sync → sync their loops now (takes a minute; check GET /dotloop/me after).
- DELETE /dotloop/me → disconnect dotloop and remove the copied loops.
- GET /dotloop/loops → their synced loops (transactions): name, status, address, dates. Staff can add ?agent=<email> for one agent or ?all=1 for everyone.

## Follow Up Boss (copies Hub leads into their FUB)
- GET /fub/me → whether connected, enabled, last copy and errors.
- To connect: they paste their own FUB API key at /settings?app=follow-up-boss. Never take the key in the chat.
- PATCH /fub/me {"enabled": true|false} → pause or resume copying leads.
- DELETE /fub/me → disconnect (removes the saved key).

## reZEN (Real Brokerage)
- GET /rezen/me → {connection: {accountLabel, keyHint, connectedAt} | null}: whether their own reZEN account is connected (null = not connected). accountLabel is their reZEN name and email.
- To connect: reZEN has no sign-in page for other apps, so they create an API key in reZEN and paste it in the reZEN row of App connections. Button {"label": "Connect reZEN", "open": "/settings?app=rezen-real"} (it opens the key form). Never take the key or their reZEN password in the chat.
- DELETE /rezen/me → disconnect (removes the saved key).
- Connected only for now: the Hub doesn't read or copy anything from reZEN yet.

## Gmail for seller emails
- GET /google-mail → {configured, email}: the Gmail account their weekly seller emails are sent from (email null = not connected). It's one Gmail for all their listings.
- Connecting Gmail (GET /google-mail first): if configured is false, Google sign-in isn't set up yet, so say so. If already connected, say which Gmail and that it's used on all their listings. Otherwise the link is made for one listing: if they didn't name one, ask which (GET /listings/pick to find its id by address). Then POST /connect-links {"app": "google-mail", "listingId": "<id>"} → {url}, and show_buttons with {"label": "Connect Gmail", "open": url}: a one-time link (15 minutes) to Google's account picker, also from Slack and without signing in to the Hub. When done they get a Slack DM, and on the listing page Email seller › Open in Gmail writes to the seller from that Gmail. Refused in a shared Slack channel (ask them to DM you), for a listing they can't manage, and for guests: say what the Hub answered. The Hub only learns their Gmail address: it never reads or sends their mail.

## Card payments (Stripe), staff
- GET /card-payments/info → whether Stripe is connected, test or live mode, who pays the card fee. Connecting Stripe (secret key) is done in Settings › Card payments, never in the chat.

## GitHub (admins only)
Each admin can connect their own GitHub account, so the Coding desk can work in their own repositories (coding-desk skill). Nobody sees another admin's connection.
- GET /github → {configured, connection: {login, …} | null}. configured false = GitHub sign-in isn't set up on the Hub yet.
- GET /github/reach → {organizations, repositories, truncated}: the repositories the connection can work in. "Which repos can the desk use?": list them.
- Connecting happens on GitHub's own approval page in their browser: button {"label": "Connect GitHub", "open": "/settings?app=connections"} (there's no one-time link for GitHub, so in Slack they open the Hub).
- DELETE /github → disconnects (ends the Hub's access at GitHub). Coding tasks in their repositories stop working until they connect again: say so in the summary.

