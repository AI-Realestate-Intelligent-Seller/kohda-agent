---
name: listings
title: Listings
description: Listings - find them, their status, price, seller, links and weekly numbers; add or edit a listing; the listing team (co-listing agents, and staff changing the listing agent); the launch checklist; activity (showings, offers, feedback, updates); ads per channel; suggestions; the AI marketing plan; social video links and views; connecting Zillow and Zillow checks; filing ShowingTime emails; linking to Lofty.
endpoints:
  - GET /listings
  - GET /listings/pick
  - GET /listings/agents
  - GET /listings/{id}
  - POST /listings
  - PATCH /listings/{id}
  - DELETE /listings/{id}
  - GET /listings/team-choices
  - PUT /listings/{id}/team
  - PATCH /listings/{id}/steps/{key}
  - PUT /listings/{id}/metrics/{weekOf}
  - POST /listings/{id}/events
  - PATCH /listings/events/{eventId}
  - DELETE /listings/events/{eventId}
  - GET /listings/{id}/suggestions
  - POST /listings/{id}/suggestions
  - POST /listings/{id}/suggestions/refresh
  - PATCH /listings/suggestions/{suggestionId}
  - GET /listings/{id}/ads
  - PUT /listings/{id}/ads/{channel}
  - GET /listings/{id}/plan
  - POST /listings/{id}/plan
  - GET /listings/{id}/social
  - PUT /listings/{id}/social/links
  - POST /listings/{id}/social/fetch
  - GET /listings/{id}/zillow-reports
  - POST /listings/{id}/zillow-check
  - POST /listings/{id}/link-lofty
  - POST /listings/{id}/rotate-link
  - GET /listings/showing-inbox
  - POST /listings/showing-inbox/{inboxId}/assign
  - GET /listings/{id}/deck
  - POST /listings/{id}/events/showingtime
  - POST /listings/{id}/zillow-connect
  - POST /listings/zillow/forwarding-code
---
Agents see their own listings; admins and ops see everyone's. Each listing has a seller page (a private link the seller opens) that shows the launch checklist, published activity, numbers and the plan.

## Finding listings
- GET /listings?scope=mine → only theirs; ?scope=all → every listing they may see (staff: all). Each item: id, address, status, agentName, sellerName, price, stepsDone, this week's numbers, activity counts, videos (the saved video links by place: instagram, youtube, tiktok, facebook; {} = none saved). "Which listings have an Instagram Reel?" = the ones with videos.instagram: name each address, and say it means a Reel link is saved on the listing. Status is one of Preparing, Coming soon, Active, Under contract, Closed, Withdrawn: filter the list yourself ("active listings" = status Active).
- GET /listings/pick → a short id + address list, handy to find one by address.
- GET /listings/agents (staff) → agents who can own listings.
- GET /listings/{id}?section=summary|numbers|activity → one listing. summary (default): details, seller, links, launch steps. numbers: weekly views/saves/ads/social and web stats. activity: recent events.

## Adding and editing
- POST /listings: {"address": street address with house number, "sellerName": letters only, "mlsNumber"?: 6–10 digits, "priceCents"?: whole cents (e.g. $425,000 = 42500000), "sellerEmail"?, "sellerPhone"?: 10 digits, "agentUserId"?: staff only, to list for another agent}.
- PATCH /listings/{id}: any of address, mlsNumber, priceCents, status (Preparing | Coming soon | Active | Under contract | Closed | Withdrawn), photoUrl (https), sellerName, sellerEmail, sellerPhone, liveDate ("YYYY-MM-DD", within a year), weeklyEmail (true/false: the weekly email to the seller), links {zillow, website, reel, tour, youtube, tiktok, facebook, redfin, realtor: full https links, "" to clear}. Send only what changes. Price is in cents.
- DELETE /listings/{id}: removes the listing and its seller page for good. Only when they clearly ask; the summary must say it can't be undone.
- POST /listings/{id}/rotate-link: makes a new seller-page link; the old link stops working. No body.

## Launch checklist
PATCH /listings/{id}/steps/{key} with {"done": true|false, "note"?: up to 300}. Keys: media (Media day), comingSoon (Coming Soon), reel (Instagram Reel), copy (Listing copy), landing (Property website), mls (Live on MLS), broadcast (Broker broadcast), ads (Ads live), openHouse (Open house), day7 (Day-7 report), day14 (Day-14 checkpoint).

## Weekly numbers
PUT /listings/{id}/metrics/{weekOf} (weekOf = that week's Monday, "YYYY-MM-DD"): any of zillowViews, zillowSaves, mlsSaved, mlsMaybe, mlsNotInterested, adViews, adClicks, reelViews, tiktokViews, fbViews, youtubeViews (whole numbers), tiktokLink, facebookLink.

## Activity (shown to the seller once published)
- POST /listings/{id}/events: {"kind": "update"|"offer"|"showing"|"feedback", "title": 1–140, "body"?: up to 2000, "when"?: free text like "Sat 1 PM"}.
- PATCH /listings/events/{eventId}: {"status": "published"|"hidden"|"pending", "body"?: comment up to 2000}. Published = the seller sees it.
- DELETE /listings/events/{eventId}.

## Suggestions (ideas shown to the seller)
- GET /listings/{id}/suggestions; POST /listings/{id}/suggestions/refresh (re-generate drafts).
- POST /listings/{id}/suggestions: {"title": 1–120, "why"?: up to 300, "action"?: up to 300}.
- PATCH /listings/suggestions/{suggestionId}: any of title, why, action, status ("draft" | "published" | "dismissed").

## Ads per channel
- GET /listings/{id}/ads → meta, google and lofty ad records.
- PUT /listings/{id}/ads/{channel} (channel: meta | google | lofty): {"status": "not_started"|"scheduled"|"running"|"paused"|"ended", "startDate"?, "endDate"?: "YYYY-MM-DD", "reach"?, "clicks"?, "leads"?, "spend"?, "budget"?: numbers, "campaignRef"?, "adLink"?: https, "note"?}. Sends the whole record: read it first and keep the values you don't change.
(Ordering paid ad packages is in the marketing skill.)

## AI marketing plan
- GET /listings/{id}/plan → the current plan and whether one is being built.
- POST /listings/{id}/plan: {"neighborhood"?: up to 120, "notes"?: up to 1500} → builds or rebuilds it (takes a minute; check GET after).

## Social videos
- GET /listings/{id}/social → saved Reel/YouTube/TikTok/Facebook links and their views (?live=1 refreshes views first).
- PUT /listings/{id}/social/links: {"instagram"?, "youtube"?, "tiktok"?, "facebook"?: the video's full link, "" to clear} → saves links only.
- POST /listings/{id}/social/fetch: same body → saves and fetches views now (can take minutes).

## Zillow and Lofty
- GET /listings/{id}/zillow-reports → Zillow numbers collected for the listing.
- POST /listings/{id}/zillow-check → checks the Zillow page now. No body.
- Pasting a whole Zillow page is done on the listing page in the app (see the next section for connecting Zillow and the forwarding code).
- POST /listings/{id}/link-lofty → links the listing to its Lofty record (read-only data). No body.

## Showing inbox (staff)
- GET /listings/showing-inbox → ShowingTime emails that didn't match a listing.
- POST /listings/showing-inbox/{inboxId}/assign: {"listingId": "…"} → files it under that listing.

## Showing feedback, Zillow setup and the listing deck
- POST /listings/{id}/events/showingtime → files a ShowingTime email the person pasted into the chat as activity on the listing. Read the email yourself and send: {"kind": "feedback"|"showing"|"cancelled", "address": the property address as written, "mls"?, "when"? (as written, e.g. "Sat 12/13 1:00 PM"), "interest"?, "priceOpinion"?, "rating"?, "experience"?, "comments"? (up to 2000), "answers": [{"q": question, "a": answer}] (up to 30; [] when none), "buyerAgent"?}. Copy what the email says; leave out what it doesn't.
- POST /listings/{id}/zillow-connect → finds the listing on Zillow and starts collecting its numbers (it uses paid search credits; the result shows on the listing page in a minute or two). No body.
- POST /listings/zillow/forwarding-code: {"email": the Gmail address they forward Zillow emails from} → the code and steps for Gmail forwarding. Show them the steps.
- GET /listings/{id}/deck → what the listing presentation deck shows (listing, agent profile, numbers). The deck itself opens from the listing page.

## The listing team (co-listing agents)
A listing has one listing agent and up to 6 co-listing agents. Co-agents see and work the listing like the listing agent.
- GET /listings/team-choices → {items: [{id, name, email}]}: the agents who can be picked.
- PUT /listings/{id}/team {"coAgentEmails": [emails from team-choices], "agentUserId"?: id} → sets the whole team, so send every co-agent who should stay (read GET /listings/{id} first). The listing agent or staff can set co-agents; only admins and ops can change the listing agent ("agentUserId"). Newly added agents get an email. Name the agents and the address in the summary.

