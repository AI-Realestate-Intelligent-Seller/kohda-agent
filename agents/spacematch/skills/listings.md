---
name: listings
title: Listings
description: Listings - find them, their status, price, seller, links and weekly numbers; add or edit a listing; the listing team (co-listing agents, and staff changing the listing agent); the launch checklist; launch tools (photos, property facts, listing copy, MLS and Top Agent Network) and the office's Launch desk; activity (showings, offers, feedback, updates); ads per channel; suggestions; the AI marketing plan; social video links and views; connecting Zillow and Zillow checks; filing ShowingTime emails; linking to Lofty.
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
  - GET /launch-desk
  - GET /launch-desk/status
  - GET /listings/{id}/launch/sheet
  - GET /listings/{id}/launch/media
  - PUT /listings/{id}/launch/link
  - PUT /listings/{id}/launch/facts
  - PUT /listings/{id}/launch/copy
  - POST /listings/{id}/launch/draft
  - POST /listings/{id}/launch/approve-copy
  - PUT /listings/{id}/launch/mls
  - PUT /listings/{id}/launch/tan
  - GET /listings/{id}/hand-deliver
  - POST /listings/{id}/hand-deliver
---
Agents see their own listings; admins and ops see everyone's. Each listing has a seller page (a private link the seller opens) that shows the launch checklist, published activity, numbers and the plan.

## Finding listings
- GET /listings?scope=mine → only theirs; ?scope=all → every listing they may see (staff: all). Each item: id, address, status, agentName, sellerName, price, stepsDone, this week's numbers, activity counts, videos (the saved video links by place: instagram, youtube, tiktok, facebook; {} = none saved). "Which listings have an Instagram Reel?" = the ones with videos.instagram: name each address, and say it means a Reel link is saved on the listing. Status is one of Preparing, Coming soon, Active, Under contract, Closed, Withdrawn: filter the list yourself ("active listings" = status Active).
- GET /listings/pick → a short id + address list, handy to find one by address.
- GET /listings/agents (staff) → agents who can own listings.
- GET /listings/{id}?section=summary|numbers|activity → one listing. summary (default): details, seller, links, launch steps. numbers: weekly views/saves/ads/social and web stats. activity: recent events.

## Adding and editing
- POST /listings: {"address": street address with house number, "sellerName": letters only, "mlsNumber"?: 6–10 digits, "priceCents"?: whole cents (e.g. $425,000 = 42500000), "sellerEmail"?, "sellerPhone"?: 10 digits, "agentUserId"?: staff only, to list for another agent}.
- PATCH /listings/{id}: any of address, mlsNumber, priceCents, status (Preparing | Coming soon | Active | Under contract | Closed | Withdrawn), photoUrl (https), sellerName, sellerEmail, sellerPhone, liveDate ("YYYY-MM-DD", within a year), weeklyEmail (true/false: the weekly email to the seller), links {zillow, homes (a homes.com/property/… link), website, reel, tour, youtube, tiktok, facebook, redfin, realtor: full https links, "" to clear}. Send only what changes. Price is in cents.
- DELETE /listings/{id}: removes the listing and its seller page for good. Only when they clearly ask; the summary must say it can't be undone.
- POST /listings/{id}/rotate-link: makes a new seller-page link; the old link stops working. No body.

## Launch checklist
PATCH /listings/{id}/steps/{key} with {"done": true|false, "note"?: up to 300}. Keys: media (Media day), comingSoon (Coming Soon), reel (Instagram Reel), copy (Listing copy), landing (Property website), mls (Live on MLS), broadcast (Broker broadcast), ads (Ads live), openHouse (Open house), day7 (Day-7 report), day14 (Day-14 checkpoint).

Some steps check themselves off: media (first photo), copy (approved), mls (MLS # saved as Active), broadcast (added to Top Agent Network), landing and reel (link added), openHouse, day7 and day14 (by date).

## Launch tools and the Launch desk
The agent adds photos, facts and approved copy. The office then enters the home in MLS and Top Agent Network (TAN) from one sheet. The listing team can use everything here. The office (admins, ops) can only use the desk, the sheet, mls and tan on listings that aren't theirs.
- GET /launch-desk (office only) → every open listing and its tasks. ready true = the office can do it now; "why" says what it waits for.
- GET /launch-desk/status (optional ?listing={id}) → each launch as a timeline: every step with state done | now | next | problem | skip, its date and why. Agents get their own listings, the office gets all. Use it for "where is my launch?", "what's next?" or "when does it go live?".
- GET /listings/{id}/launch/sheet → facts, copy, photos, MLS # and TAN state on one page (/listings/{id}/sheet in the app).
- GET /listings/{id}/launch/media → uploaded photos and videos. Uploading is done on the listing page, Launch tools tab: send them there.
- PUT /listings/{id}/launch/link: {"url": the photographer's delivery link, "" to clear}.
- PUT /listings/{id}/launch/facts: {"facts": {propertyType, beds, bathsFull, bathsHalf, sqft, yearBuilt, lotSize, pin, taxes, hoa, parking, basement, schools, features, showing, possession: all text}}. It replaces all the facts: read them first (GET /listings/{id}) and send them back with the change. Only facts the person gave you, never guesses.
- POST /listings/{id}/launch/draft → writes the MLS remarks, the TAN post and the social caption from the saved facts. It replaces the current copy and removes its approval: say so first if copy exists. No body.
- PUT /listings/{id}/launch/copy: any of {"remarks", "tan", "caption"}. A change removes the approval.
- POST /listings/{id}/launch/approve-copy → approves it. Show them the full text first. With photos in and no MLS # yet, the office gets one email that it is ready. No body.
- PUT /listings/{id}/launch/mls: {"mlsNumber": 6-10 digits, "mlsStatus": "Private"|"Active"}. Active also makes the listing Active and shows it live to the seller. {"mlsNumber": null} clears it.
- PUT /listings/{id}/launch/tan: {"done": true|false}.
This only records what was done in MLS and TAN. The Hub doesn't enter anything there itself.

## Hand-deliver cards (free)
Cards for the nearest owners. The agent prints them and walks them over. Nothing is mailed or charged. Cook County only, listing team only.
- GET /listings/{id}/hand-deliver → the sets made so far: card, homes, miles to walk, printed or not, QR scans and replies.
- POST /listings/{id}/hand-deliver: {"design": "justlisted"|"value"|"market", "count": 50|100|200, "condos": true to include condos and townhomes} → finds the homes and makes the cards (up to a minute). One set per card design. "justlisted" needs the listing Active and not private in MLS. The print file and the walking route download on the listing page, Launch tools tab: send them there.

## Weekly numbers
PUT /listings/{id}/metrics/{weekOf} (weekOf = that week's Monday, "YYYY-MM-DD"): any of zillowViews, zillowSaves, mlsSaved, mlsMaybe, mlsNotInterested, adViews, adClicks, reelViews, tiktokViews, fbViews, youtubeViews, homesViews, homesFavorites (whole numbers), tiktokLink, facebookLink. It replaces the week: read GET /listings/{id}?section=numbers first and send the week's other numbers back too. homesViews and homesFavorites are totals so far, copied from the Homes.com member dashboard.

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

## Homes.com
The Hub reads Homes.com's emails twice a day. They fill the listing's link (links.homes) and tags (homesPage: liveAt, popularAt, hotAt), and post an update on the seller's page. The Hub can't read views and favorites from Homes.com: the agent types them in the weekly numbers.

## Showing inbox (staff)
- GET /listings/showing-inbox → ShowingTime emails that didn't match a listing.
- POST /listings/showing-inbox/{inboxId}/assign: {"listingId": "…"} → files it under that listing.

## Showing feedback, Zillow setup and the listing deck
- POST /listings/{id}/events/showingtime → files a ShowingTime email the person pasted into the chat as activity on the listing. Read the email yourself and send: {"kind": "feedback"|"showing"|"cancelled", "address": the property address as written, "mls"?, "when"? (as written, e.g. "Sat 12/13 1:00 PM"), "interest"?, "priceOpinion"?, "rating"?, "experience"?, "comments"? (up to 2000), "answers": [{"q": question, "a": answer}] (up to 30; [] when none), "buyerAgent"?}. Copy what the email says; leave out what it doesn't.
- POST /listings/{id}/zillow-connect → finds the listing on Zillow and starts collecting its numbers (it uses paid search credits; the result shows on the listing page in a minute or two). No body.
- POST /listings/zillow/forwarding-code: {"email": the Gmail address they forward Zillow emails from} → the code and steps for Gmail forwarding. Show them the steps.
- GET /listings/{id}/deck → what the listing presentation deck shows (listing, agent profile, numbers). To make the PDF, use the documents skill (POST /documents/deck with the listingId).

## The listing team (co-listing agents)
A listing has one listing agent and up to 6 co-listing agents. Co-agents see and work the listing like the listing agent.
- GET /listings/team-choices → {items: [{id, name, email}]}: the agents who can be picked.
- PUT /listings/{id}/team {"coAgentEmails": [emails from team-choices], "agentUserId"?: id} → sets the whole team, so send every co-agent who should stay (read GET /listings/{id} first). The listing agent or staff can set co-agents; only admins and ops can change the listing agent ("agentUserId"). Newly added agents get an email. Name the agents and the address in the summary.

