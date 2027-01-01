---
name: marketing
title: Marketing
description: Paid and free marketing - seller lists and "Mail it for me" postcards, Postcards (mailers), ad packages for listings, Market me (Google reviews, market areas and stats), the Why SpaceMatch prospect link and their own public agent page (My page), the cash buyer page link, and decks and guides they sent to clients (Send to client) with opens.
endpoints:
  - GET /seller-lists/config
  - GET /seller-lists/zip/{zip}
  - GET /seller-lists/mine
  - GET /seller-lists/orders
  - GET /seller-lists/{id}/mail
  - GET /seller-lists/copy-address
  - PUT /seller-lists/copy-address
  - POST /seller-lists
  - POST /seller-lists/{id}/cancel
  - POST /seller-lists/{id}/sent
  - POST /seller-lists/{id}/payment
  - POST /seller-lists/{id}/waive
  - POST /seller-lists/{id}/admin-cancel
  - POST /seller-lists/{id}/retry
  - POST /seller-lists/{id}/stop-series
  - POST /seller-lists/{id}/cancel-mailing
  - POST /seller-lists/{id}/retry-drop
  - GET /mailers
  - GET /mailers/{id}
  - POST /mailers/{id}/actions
  - POST /mailers/draft
  - GET /ad-orders/config
  - GET /ad-orders/mine
  - GET /ad-orders/queue
  - GET /ad-orders/listing/{listingId}
  - POST /ad-orders
  - POST /ad-orders/{id}/cancel
  - POST /ad-orders/{id}/decision
  - PATCH /ad-orders/{id}/status
  - PATCH /ad-orders/{id}/payment
  - GET /market-me/settings
  - PATCH /market-me/settings
  - GET /market-me/reviews
  - POST /market-me/reviews
  - GET /market-me/market-kit
  - PUT /market-me/market-stats
  - GET /why
  - POST /why/links
  - PATCH /why/links/{token}
  - GET /mailers/lob
  - DELETE /mailers/{id}
  - GET /seller-lists/lob-month
  - GET /why/team
  - GET /forms/cash-pages
  - GET /doc-shares/mine
---
Paid orders cost the agent money: read the price from the config first and put it in the summary. Paying by card happens in the app (a Stripe page), never in the chat. "Payment confirmers" are the office staff who confirm Zelle payments.

## Seller lists (/seller-lists): homeowner lists by ZIP (Cook County), optionally mailed as postcards
- GET /seller-lists/config → prices, first-free status, unpaid orders (staff: also agents). GET /seller-lists/zip/{zip} → whether a list can be built for that ZIP.
- GET /seller-lists/mine → their orders and status. GET /seller-lists/orders (staff) → every order and totals.
- POST /seller-lists: {"zips": up to 10 ZIPs, "years": 0|5|7|10|15|20 (owned at least this many years; 0 = any), "types": "half"|"both"|"sfr"|"condo", "top": 0|200|400|800 (0 = everyone), "skipTrusts": true|false, "mail"?: "once"|"series" (also mail postcards; omit for the list only), "as"?: agent email (staff ordering for an agent)}. Building orders use "buildings": [{address, zip}] instead of zips.
- POST /seller-lists/{id}/cancel → cancel while still waiting. /sent → "I sent the payment" (Zelle). /stop-series → stop the remaining postcards of a series. /cancel-mailing → cancel mailing before card 1 is paid. Bodies: {} (or {"note"?}).
- Payment confirmers: /payment {"received": true|false, "note"?}, /waive {"note"?}, /retry-drop. Staff: /admin-cancel {"note"?}, /retry (a failed list).
- GET /seller-lists/{id}/mail → postcard drops, proofs and cards. GET/PUT /seller-lists/copy-address → where their own copy of each card goes: {line1, line2?, city, state (2 letters), zip}.

## Postcards (/mailers)
- GET /mailers → their mailings. GET /mailers/{id} → one, with households and QR scans.
- POST /mailers/{id}/actions: {"action": "proof"} | {"action": "request"} (ask the office to print) | {"action": "print", "note"?} | {"action": "cancel"}; staff: {"action": "status", "status": "draft"|"print_requested"|"mailed", "cost"?} | {"action": "approve", "payment": "paid"|"waived"}. Creating a mailing to many homes (mailing list) or with another design is done in the app.
- POST /mailers/draft {"street", "city", "state": "IL", "zip", "agentEmail"? (staff)} → {campaignId, reused, sentOn, url}: a draft home value postcard to one home, addressed to Current Resident. Nothing is mailed or charged. Ask for the ZIP if you don't have it; never guess it. reused true = there already was one for this home; sentOn = the day it was mailed (say so before they mail another). Then give the button {"label": "Open the postcard", "open": url}: they check the proof and mail it there.

Reels (ordering, status, revisions, My voice) are in the reels skill.

## Ad packages for a listing (/ad-orders)
- GET /ad-orders/config → package prices (essential, signature, luxury), open-house add-on, pay-at-closing surcharge. GET /ad-orders/mine, /ad-orders/listing/{listingId}; staff: /ad-orders/queue.
- POST /ad-orders: {"listingId", "tier": "essential"|"signature"|"luxury", "openHouse": true|false, "payment": "ahead"|"closing", "authorized": true, "note"?}. authorized means they agree to the charge: only when they clearly asked to order, with the total in the summary.
- POST /ad-orders/{id}/cancel. Admins: /decision {"action": "approve"|"decline", "tier"?, "note"?}; PATCH /status {"status": "approved"|"live"|"done"}; PATCH /payment {"paymentStatus": "unpaid"|"paid"|"deducted"|"rolled", "note"?}.

## Market me (/market-me)
- GET /market-me/settings → their Google review link and market areas. PATCH: {"reviewUrl"?: Google review link or "" (use the SpaceMatch page), "areas"?: area keys}.
- GET /market-me/reviews → review requests sent. POST /market-me/reviews: {"clientName": letters, "channel": "text"|"email"|"copy"} → creates a review-request link to send the client.
- GET /market-me/market-kit → their market report kit. PUT /market-me/market-stats: {"area", "month": "YYYY-MM", "median": dollars, "sales", "domMedian", "active"} (whole numbers).

## Why SpaceMatch link (/why)
- GET /why → their prospect links and how prospects engaged.
- POST /why/links: {"prospectName", "path": "sell"|"buy"|"both", "channel": "text"|"email"|"copy"|"qr"|"present"} → a personal link for a prospect.
- PATCH /why/links/{token}: {"channel": …}.

## More on mailings and Why SpaceMatch
- GET /mailers/lob → this month's mailed postcards, the price per card, and whether this person can confirm payments. GET /seller-lists/lob-month (staff) → the live postcards sent this month.
- DELETE /mailers/{id} → deletes a draft postcard mailing that was never used (no order, no scans or replies). Anything else can be cancelled, not deleted.
- GET /why/team (staff) → which agents use their Why SpaceMatch link, and how much.

## My page (/my-page)
Their public agent page (photo, bio, reviews, contact buttons) at /m/<their slug>, the same page their Why SpaceMatch links open. Button: {"label": "Open my page", "open": "/my-page"} (preview, copy the link, edit).

## Cash buyer page (/cash-buyers)
Each agent has a personal cash buyer page at /cash/<their name>: a short form for buyers paying cash. Answers go to their Inbox and email.
- GET /forms/cash-pages → {items: [{name, mine, path, url}], staff} (staff see every agent's). Hand it over: {"label": "Copy my cash buyer link", "copy": url}, {"label": "Open it", "open": path}.

## Send to client (decks and guides)
On Listing decks (/presentations) an agent picks decks and guides and sends one link (/d/<token>) by text, email or copy; the Hub counts the client's opens. The files are made in their browser, so sending is done there: button {"label": "Send to a client", "open": "/presentations"}.
- GET /doc-shares/mine (staff: ?agentEmail=) → {items: their last 8 sends, each {clientName, channel, titles, url, createdAt, opens, firstOpenedAt, lastOpenedAt}}. "Did Maria open the decks I sent?": answer from opens and lastOpenedAt.

