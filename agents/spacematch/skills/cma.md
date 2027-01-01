---
name: cma
title: CMA requests
description: CMAs (pricing reports) - make one for any home (the CMA Builder on a listing, creating the listing first when the home isn't on the Hub), buyer offer reviews, lease / rental CMAs (monthly rent), check status and the value range, the report PDF, comparables, publish to the seller; the seller's private report link and how often they opened it; letting another agent view a CMA, and CMAs shared with them; the monthly CMA limit, extra CMAs waiting for an admin's approval and the limits switch (admins); older CMA requests (start them in the CMA Builder).
endpoints:
  - GET /listings/pick
  - POST /listings
  - GET /cma/me
  - GET /cma/quota
  - GET /cma
  - GET /cma/{id}
  - POST /cma
  - PUT /cma/{id}
  - POST /cma/{id}/list-price
  - POST /cma/{id}/approval
  - POST /cma/{id}/start
  - POST /cma/dispatch
  - GET /listings/{id}/cma
  - GET /listings/{id}/cma/status
  - GET /listings/{id}/cma/history
  - GET /listings/{id}/cma/providers
  - GET /listings/{id}/cma/defaults
  - POST /listings/{id}/cma/request
  - GET /cma-reports
  - GET /cma-reports/{id}
  - PATCH /cma-reports/{id}
  - GET /cma-reports/{id}/comparables
  - PATCH /cma-reports/{id}/comparables/{comparableId}
  - PUT /cma-reports/{id}/comparables/selection
  - POST /cma-reports/{id}/calculate
  - POST /cma-reports/{id}/publish
  - POST /cma-reports/{id}/revise
  - POST /cma-reports/{id}/refresh
  - POST /cma-reports/{id}/retry
  - POST /cma-reports/{id}/cancel
  - GET /cma-reports/{id}/pdf
  - GET /listings/{id}/cma/context
  - GET /listings/{id}/cma/facts
  - POST /cma-reports/{id}/comparables
  - DELETE /cma-reports/{id}/comparables/{comparableId}
  - POST /cma-reports/{id}/comparables/enrich
  - GET /cma-reports/{id}/comparables/enrich
  - POST /cma-reports/{id}/import
  - POST /cma/uploads
  - GET /listings/{id}/cma/shares
  - POST /listings/{id}/cma/shares
  - DELETE /listings/{id}/cma/shares/{email}
  - GET /listings/{id}/cma/report-link
  - POST /listings/{id}/cma/report-link
  - GET /cma-reports/shared
  - GET /cma-reports/shared/{listingId}
  - POST /cma-reports/{id}/approval
  - GET /settings/cma-limits
  - PUT /settings/cma-limits
---
## A CMA for any home (do this, in order)
Every new sale CMA is made by the CMA Builder, and the Builder works on a listing. This is how the Hub's own "Request a CMA" form works too.
When they ask for a CMA, CMA report, pricing report or value for a home ("my listing on Elm St", "this listing", "a CMA for 12 Oak Ave", a seller they're about to meet):
1. Find the listing: GET /listings/pick and match the address they said (ask which one only if several match). If they're on a listing's page, that's the one.
   - Not on the Hub yet: it needs a listing first. Propose POST /listings {"address": the full address with city, state and ZIP (e.g. "4826 E Magnus Dr, San Tan Valley, AZ 85140"), "sellerName": the owner's / client's name (ask if you don't know it)} and add "priceCents" or "mlsNumber" only if they gave them. In the Confirm card's summary say it's added as a Preparing listing so the CMA can run on it. Once it's created, carry on with its id in the same turn.
2. GET /listings/{id}/cma → its current report.
   - A report exists: answer with its status and, when it has one, the value range and recommended list price from the report, word for word. Then hand it over (next section).
   - It's still collecting (GET /listings/{id}/cma/status): say so and give the "Open the CMA" button.
   - No report: GET /listings/{id}/cma/defaults and start one with POST /listings/{id}/cma/request built from those defaults. Put the facts they gave you (beds, baths, square feet, year built, condition, property type) into "subject", and anything else they said into "instructions"; change nothing else (Confirm card). Then "Open the CMA" open /listings/{id}/cma, and say the Hub is collecting comparables now (usually a few minutes) and the report opens there; they can ask you for it again once it's in. Every run also gathers comparables from Zillow, Redfin and Realtor.com on its own, whatever provider it uses ("manual" included), so never tell them they have to add comparables themselves; they can add more if they like.

### Handing over the report (always, whenever they ask for, finish or publish a CMA)
They want the report itself, in this reply. When its status is ready_for_review, draft or published, show_buttons: {"label": "Open the PDF", "open": "/api/v1/cma-reports/{reportId}/pdf?view=1"} and {"label": "Open the CMA", "open": "/listings/{listingId}/cma"}, with the real ids. That PDF link always works: if the file is still being made, its page waits and then shows it. So don't look the PDF up first, don't say it isn't ready, and don't ask them to come back later. It doesn't have to be published to open the PDF.

### "Add an executive summary and give me the report" (finishing one)
1. GET /cma-reports/{reportId} for the numbers. Publishing needs both an executive summary and a pricing recommendation: write whichever is missing from the report's own numbers and the listing's facts, or use their words.
2. PATCH /cma-reports/{reportId} with them (Confirm card shows the text).
3. Once saved, carry on in the same turn: if they only asked for the report, hand it over now. If they asked to publish, propose POST /cma-reports/{reportId}/publish next; once published, hand it over in that same reply.
Never end with only "it's published" or "it's saved": the last message always has the "Open the PDF" button.

Never write the CMA yourself: no values, comparables, price ranges or market commentary from your own knowledge (its summary and recommendation texts use only the report's own numbers), and no documents/pdf for a CMA.
Never POST /cma for a new CMA, sale or lease: use the CMA Builder steps (above for a sale, below for a lease).

## A lease / rental CMA (monthly rent)
When they want the rent a home should lease for ("lease CMA", "rental analysis", "what can the owner get in rent"):
1. Find or add the listing exactly as in step 1 above.
2. GET /listings/{id}/cma → if a report is open, answer from it (a lease report's numbers are monthly rents).
3. No open report: GET /listings/{id}/cma/defaults, then POST /listings/{id}/cma/request built from those defaults with: "reportType": "lease", "provider": "rentals" for a house, condo, townhome or apartment ("manual" for a commercial space: the agent adds those comparables), "statuses": ["active"], and "subject" with the facts they gave (beds, baths, sq ft, property type, condition) and "askingPrice" = the monthly rent the owner wants, if they said one. Lease details (parking, laundry, pets, furnished, utilities, lease term, available date) go in "instructions". Change nothing else (Confirm card).
4. Then "Open the CMA" open /listings/{id}/cma and say the Hub is collecting asking rents for similar homes nearby from Zillow and Realtor.com now (a few minutes). Every price in that report is a monthly rent: say "$2,350 a month", never a sale value.
A lease report is for the owner: publishing it freezes the version for the PDF; it never shows on the seller's page.

## Older CMA requests
Requests made with the older forms (GET /cma). One still "submitted" ("Queued") moves into the CMA Builder: the Hub starts a few of the oldest every 30 minutes, or right away with POST /cma/{id}/start (its agent or an admin; Confirm card) → it finds or adds the listing for that address, starts the CMA there and returns {listingId, reportId}; then give "Open the CMA" /listings/{listingId}/cma. If it comes back "needs_info", read its statusNote to them. One with a builderListingId is already in the Builder: answer from GET /listings/{builderListingId}/cma.
- POST /cma/dispatch {"limit"?: 1-25, default 5} (admins) → starts the oldest queued requests in the CMA Builder now → {moved, needsInfo}.
- GET /cma/me → their CMA defaults (name, email, phone, branding). GET /cma/quota?agentName= → how many they can still request this month.
- GET /cma → their requests (staff: everyone's) with status: submitted, building, needs_info, approval, ready, revision, failed. GET /cma/{id} → one, with the value range, recommended list price and file links when ready.
- POST /cma → files an older-style request (don't use it for a new CMA; see above). Required: agentName, agentEmail, clientName (letters), street (with house number), city, zip (5 digits), propertyType (e.g. "Single family", "Condo", "Townhome", "2-4 unit"), condition (e.g. "Average / well maintained"), purpose (why they need it, e.g. "Listing appointment"), branding ("SpaceMatch" unless they say otherwise). Optional: reportType "sale"|"lease" (default sale), kind "residential"|"commercial", state (2 letters, default IL), unit, agentPhone, clientEmail, clientPhone, beds ("3"), bathsFull ("2"), bathsHalf ("1"), sqft ("1,850"), yearBuilt ("1998"), basement, garage, hoaDues, upgrades [{item, year?, notes?}], otherUpgrades, knownIssues, sellerPriceExpectation, timeline, neededBy ("YYYY-MM-DD"), schools, compNotes, notes. Numbers are text. Fill agent fields from GET /cma/me. Ask for anything required that you don't know; files are attached in the app.
- PUT /cma/{id} → update a request (same fields as POST; send the whole request, read it first).
- POST /cma/{id}/list-price: {"listPrice": dollars, "note"?} → the price they and the seller chose.
- POST /cma/{id}/approval (admins): {"approve": true|false}.

## CMA Builder (on a listing)
- GET /listings/{id}/cma → the listing's current CMA report; /status → progress; /history?limit=&offset= → past reports.
- GET /listings/{id}/cma/providers → data sources (pick one for provider; the defaults already pick the best available). Online comparables (Zillow, Redfin, Realtor.com) are added on every run on top of the provider's. GET /listings/{id}/cma/defaults → prefilled request.
- POST /listings/{id}/cma/request → start collecting: {"subject": {address, propertyType: single_family|townhome|condo|multi_2_4|land|other, beds?, baths?, sqft?, yearBuilt?, condition?: "Needs work"|"Original / dated"|"Average / well maintained"|"Partially updated"|"Fully renovated", askingPrice?, mlsNumber?, …}, "radiusMi": 0.5|1|3|5, "soldWithinDays": 90|180|365, "statuses": ["sold","active","pending"] (at least one), "provider": from providers, "propertyTypes"?: [...], "instructions"?}. Start from GET defaults and change only what they ask.
- GET /cma-reports → their reports. GET /cma-reports/{id} → content, value, status.
- PATCH /cma-reports/{id} → edit: {"content": {executiveSummary, agentIntroduction, pricingRecommendation, marketingRecommendations, comparableNotes, recommendedLow, recommendedHigh, recommendedListPrice (dollars), …}, "override"?: {"value": dollars, "reason": 10+ characters} or null}. Send only what changes.
- GET /cma-reports/{id}/comparables. PATCH /cma-reports/{id}/comparables/{comparableId}: {"selected"?: bool, "notes"?, "adjustments"?: [{category: size|bedrooms|bathrooms|condition|renovation|garage|lot|location|features|other, amount: dollars (not 0), reason}]}. PUT /cma-reports/{id}/comparables/selection: {"selectedIds": [...]} (the full set used).
- POST /cma-reports/{id}/calculate → recompute the value. /refresh {"provider"?, "refreshPortals"?} → collect again. /retry → retry a failed run. /cancel → stop a run. /revise → reopen a published report.
- POST /cma-reports/{id}/publish: {"confirm": true} → the seller sees it on their page. Say so in the summary.
- When a CMA finishes, the person gets an email, a phone notification and a Slack message (if they are in the connected Slack) with the PDF. Tell them so after starting one; don't promise to write in this chat.
- The PDF: give the button from "Handing over the report"; no lookup needed. (GET /cma-reports/{id}/pdf → {status: ready|rendering, url} only says whether it's made yet.)

## Files on a CMA request
Documents they attach in this chat (photos, a PDF, a spreadsheet; up to 50 MB each) can go on a request's Documents: POST /cma/uploads {"upload": "up:…"} → {storageId, name, size, contentType}. Add that object to "attachments" on POST /cma (new request) or PUT /cma/{id} (existing one: send the current attachments plus the new ones, so read it first). Copying the file in runs at once (no Confirm) and changes nothing on its own; the request is changed only by the POST/PUT.

## More on the CMA Builder
- GET /listings/{id}/cma/context → the listing's marketing numbers (views, saves, showings, feedback) for the report's marketing section. Not a valuation.
- GET /listings/{id}/cma/facts → the published facts the report and the AI plan may use.
- POST /cma-reports/{id}/comparables → add a comparable the person gives you: {"status": "sold"|"pending"|"active"|"off_market", "address" (with a house number), "city"?, "state"? (2 letters), "zip"? (5 digits), "propertyType"?: single_family|townhome|condo|multi_2_4|land|other, "listPrice"?, "originalListPrice"?, "soldPrice"?, "soldDate"? ("YYYY-MM-DD"), "listDate"?, "daysOnMarket"?, "beds"?, "baths"?, "sqft"?, "lotSqft"?, "yearBuilt"?, "condition"? (same choices as the subject), "garageSpaces"?, "distanceMi"?, "sourceUrl"?, "notes"?}. Prices in dollars (a lease CMA's are monthly rents, e.g. 2150). A sold one needs soldPrice and soldDate; the others need listPrice. Only what they told you; never invent figures.
- DELETE /cma-reports/{id}/comparables/{comparableId} → removes a comparable the agent added. To leave out a collected one, set "selected": false instead.
- POST /cma-reports/{id}/comparables/enrich: {"after"?: comparableId to continue from} → fetches more details for the comparables from their listing pages (uses paid search credits). GET /cma-reports/{id}/comparables/enrich → its progress.
- POST /cma-reports/{id}/import: {"csv": the CSV text} → adds comparables from a CSV the person pasted (an MLS export). A CSV file they attached in this chat: {"upload": "up:…"} instead.

## Buyer offer review (a CMA for their buyer)
For a buyer deciding what to offer on a home ("what should my buyer offer on 12 Oak", "buyer CMA"): the home needs to be a Hub listing (step 1 above). Start it like a sale CMA, with "reportType": "buyer" and "buyerName": the buyer's name in POST /listings/{id}/cma/request. Its recommendation is an offer price, not a list price, and it never reaches the seller: never publish it as a seller report or send its link to a seller. "reportStyle": "numbers" makes a short numbers-only report; "full" (the default) is the full report. A plain sale CMA for the seller is "reportType": "seller" (the default).

## The monthly limit and approvals
- When limits are on, each agent gets a number of new CMAs a month (GET /cma/quota → what's left) and the team a total. Past that, a new CMA waits with status "approval" until an admin approves it: tell the agent it's waiting for an admin.
- Admins: a CMA Builder report waiting for approval → POST /cma-reports/{reportId}/approval {"approve": true|false} (decline stops it). An older request → POST /cma/{id}/approval {"approve": true|false}. Say whose CMA and which address in the summary.
- Admins: GET /settings/cma-limits → {enabled, agentCap, teamCap}. PUT /settings/cma-limits {"enabled": bool, "agentCap": 1-500, "teamCap": ≥ agentCap} → send all three. Turning limits off starts everything that was waiting; say so in the summary.

## The seller's private report link
After the seller CMA is published, the seller gets their own link to it: always the latest published seller report (buyer reviews and lease reports never), with the PDF and a print button, no sign-in.
- GET /listings/{id}/cma/report-link → {link: {url, path, opens, firstOpenedAt, lastOpenedAt} | null, published}. "Has the seller opened it?": answer from opens and lastOpenedAt.
- POST /listings/{id}/cma/report-link → makes it for an older CMA that doesn't have one yet (only once a seller CMA is published).
- To hand it over: show_buttons {"label": "Copy the seller's link", "copy": url} and {"label": "Open it", "open": path}. It's the seller's private link: give it only to its agent or staff.

## Letting another agent view a CMA
The listing agent or staff can let up to 10 teammates view a listing's CMA (every version): the report, PDF, value and chosen comparables. They can't change it. They get an email.
- GET /listings/{id}/cma/shares → {viewers: [{email, name, sharedByName, at}], options: [{email, name}]} (options = who it can be shared with).
- POST /listings/{id}/cma/shares {"emails": [from options]} → share. Name the agents and the address in the summary.
- DELETE /listings/{id}/cma/shares/{email} → stop sharing with one agent.
- Shared with them: GET /cma-reports/shared → the CMAs others shared with them. GET /cma-reports/shared/{listingId} → that CMA's value range, list price and comparables (answer from it, word for word). Button: {"label": "View the CMA", "open": "/requests/shared/{listingId}"}.

