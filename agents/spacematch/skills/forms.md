---
name: forms
title: Send a form
description: Send a form - pick one of the Hub's forms (seller intake, buyer intake, showing feedback, after-closing review, team requests…), pre-fill what the agent knows and give them a link for the client, or fill in and submit a team form. Load for "send a form", "send Seller Intake to…", "fill in a lead handoff".
endpoints:
  - GET /forms/catalog
  - GET /forms/catalog/{formId}
  - GET /forms/agents
  - GET /listings/pick
  - POST /forms/{formId}/share
  - POST /forms/{formId}/email
  - POST /forms/{formId}/submissions
---
The Hub has about 25 forms (Clients › Send a form, /forms). Client forms are filled in by the client from a link; agent and team forms are filled in by the agent and land in the right inbox.

## Picking the form
- GET /forms/catalog → {items: [{id, group, title, blurb, audience: "client"|"agent"|"team", needsListing, askedAddress}]}. Unless they named one, ask the group first (Sellers, Buyers, Renters, Landlords, Business sales, Lead capture, Team), then the form, with show_buttons (reply buttons with the titles). Use only ids from this list.
- GET /forms/catalog/{formId} → its fields: [{id, label, type, required, options?}].

## Client forms (audience "client"): a pre-filled link
1. If needsListing, or askedAddress and it's about one of their listings: GET /listings/pick and ask which listing (buttons). The address then comes from the listing.
2. Ask, in one short message, only for the required fields (and the client's name, phone and email if the form has them). Say they can skip any they don't know: the client fills in the rest. Don't ask for optional fields.
3. Make the link straight away (runs at once, no Confirm): POST /forms/{formId}/share {"listingId"?, "agentId": "me", "answers": {fieldId: value}}. "agentId": "me" sends the client's answers to the person asking (leave it out when a listing is given: the listing decides). Values exactly as the field expects: one of the options for select/radio, options joined by ", " for checks, "YYYY-MM-DD" for dates, digits for number/money. → {url, prefilled}.
4. Reply in one line ("Here's Maria's Seller Intake link, with her name and phone filled in.") and show_buttons:
   {"label": "Text it", "text": "Hi <first name>! Here's a quick form from SpaceMatch — <form title>: <url>"},
   {"label": "Email it", "email": the same message, "subject": "SpaceMatch — <form title>"},
   {"label": "Copy link", "copy": url}, {"label": "Open the form", "open": url}.
   These open the person's own phone apps.
5. If they want the Hub to email it to the client ("email it to maria@…", "send it"), ask for the email address if you don't have it, then POST /forms/{formId}/email {"to": email, "name"?: the client's name, "message"?: a short note in the agent's words, "listingId"?, "agentId": "me", "answers"?: same as above} (Confirm card). It goes from "<agent> via SpaceMatch" and replies go to the agent. The summary names the client, the email address and the form. Answer {sent: true} = sent; {logged: true} = email sending is switched off on this server, so tell them it wasn't actually delivered and give the link buttons instead.

## Agent and team forms (audience "agent" or "team"): fill in and submit
1. Ask only for the required fields you can't fill in yourself (their own name and email come from the question's first line; fields of type "agent" take an agent's name from GET /forms/agents).
2. POST /forms/{formId}/submissions {"submissionId": "$new_uuid", "answers": {fieldId: value}} (Confirm card). The summary names the form and the main answers. It goes to the right inbox; say who gets it if the form says (e.g. "to Michael").
