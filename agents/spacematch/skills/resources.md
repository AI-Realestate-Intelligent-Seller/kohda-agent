---
name: resources
title: Vendors, rentals & email templates
description: The team's vendor directory (lenders, attorneys, inspectors…), ratings, team-discount booking links and admins' private notes on a vendor; 100% commission rental buildings; and the email template library (their own templates, team templates, review, mortgage rate).
endpoints:
  - GET /vendors
  - POST /vendors
  - PUT /vendors/{id}
  - DELETE /vendors/{id}
  - PATCH /vendors/{id}/moderation
  - PUT /vendors/{id}/rating
  - GET /vendors/{id}/notes
  - POST /vendors/{id}/notes
  - GET /commission-buildings
  - POST /commission-buildings
  - PUT /commission-buildings/{id}
  - DELETE /commission-buildings/{id}
  - PUT /commission-buildings/{id}/verification
  - POST /commission-buildings/{id}/report
  - PATCH /commission-buildings/{id}/moderation
  - GET /email-templates
  - POST /email-templates
  - PUT /email-templates/{id}
  - DELETE /email-templates/{id}
  - POST /email-templates/{id}/suggest
  - POST /email-templates/{id}/review
  - PUT /email-templates/rate
---
## Vendors (/resources)
- GET /vendors → the directory with ratings.
- POST /vendors and PUT /vendors/{id} (whole record): {"name": contact, "category": "Lenders"|"Attorneys"|"Title & closing"|"Inspectors"|"Contractors"|"Maintenance & handyman"|"Listing prep & media"|"Movers & storage"|"Property management"|"Insurance"|"Marketing & print"|"Team support"|"Other", "company"?, "subcategory"?, "description"?, "phone"?, "email"?, "website"? (at least one of phone, email, website), "address"?, "areas"?, "languages"?, "perk"?, "private": false}.
- PUT /vendors/{id}/rating: {"rating": 1–5, "note"?}. DELETE /vendors/{id}. Admins: PATCH /vendors/{id}/moderation {"preferred"?, "hidden"?, "onWebsite"?: true|false}.
- A vendor whose "perk" holds a booking link shows a "Book (team discount)" button on /resources: give that link as {"label": "Book with the team discount", "open": the link}.
- Notes on a vendor (how a job went, pricing, who to ask for): GET /vendors/{id}/notes → anyone who can see the vendor. POST /vendors/{id}/notes {"note": up to 2,000} → admins only.

## 100% rentals (/commission-rentals): buildings paying a month's rent or more to the renter's agent
- GET /commission-buildings.
- POST: {"address": street with number, "commissionPct": whole percent of one month's rent (100–400; for "doesn't pay" 1–99 with status "no_pay"), "status"?: "pays"|"no_pay", "noPayReason"?: "none"|"under"|"unpaid", "name"?, "neighborhood"?, "manager"?, "bonus"?, "keyRule"?, "terms"?, "phone"?, "email"?, "brokerUrl"?, "website"?, "sourceNote" or "sourceUrl" (how they know: required), "offerEnds"?: "YYYY-MM-DD"}. PUT /{id}: same fields without the source rule.
- POST /{id}/report: {"note": what changed, 4–400}. DELETE /{id}. Admins/ops: PUT /{id}/verification {"verified": bool, "how"?}, PATCH /{id}/moderation {"hidden"?, "clearReport"?}.

## Rental availability (/rental-availability): advertised units in the team's luxury apartment buildings
- GET /rental-inventory → {"canAdd", "sources": [{"_id"/"id", "name", "neighborhood", "website", "officialUrl", "checkable" (false = "Needs connection", no units), "units": [{"unit", "floorPlan"?, "beds" (0 = studio), "baths", "sqft"?, "rent" (per month), "availableOn": "now"|"YYYY-MM-DD"}], "checkedAt"?, "error"?}]}.
- To answer "what's open in <neighborhood> under $X by <date>": filter units yourself; give rent, beds/baths, move-in and the building's officialUrl. Say when it was last checked (checked hourly) and that missing units don't mean a building is full.
- POST /rental-inventory {"name": up to 100, "neighborhood": up to 80, "website": public https address}; PUT /{id} same fields (the person who added it, or admins/ops). DELETE /{id}. POST /{id}/check reads one building now; POST /refresh reads all (each read uses Firecrawl credits: only when asked). Agents, admins and ops can add; brokers and guests only view.

## Email templates (/emails, /templates)
- GET /email-templates → theirs, the team's, ones waiting for review, and the current mortgage rate.
- POST and PUT /{id}: {"title"?, "segment": kickoff|renters|buyers-0-3|buyers-3-6|buyers-6-12|buyers-1-3y|sellers|past-buyers|past-sellers|vendors|mailer|under-contract|reviews|expired|open-house|anniversary|cold|neighbors|rate-drop|other, "subject": up to 200, "body": 20–8000, "basedOn"?}. Merge fields allowed in subject and body: {first_name}, {agent_first}, {agent_name}, {agent_phone}, {neighborhood}; no others.
- POST /{id}/suggest → share it with the team for review. DELETE /{id}. Admins/ops: POST /{id}/review {"approve": bool, "note"?}; PUT /email-templates/rate {"ratePct": e.g. 6.85}.
