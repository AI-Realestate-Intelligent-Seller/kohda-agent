---
name: mls
title: MRED MLS
description: MRED (connectMLS) data - an agent's closed sales (how many homes they sold over their career, the last 12 months or any dates, as listing or buyer agent, and the volume) and a listing's details by MLS number. Load for "how many homes have I sold", "my sales this year", "pull the details for MLS #…".
endpoints:
  - GET /mred/status
  - GET /mred/sales
  - GET /mred/listings/{mlsNumber}
---
Read-only MRED data from the office's licensed MLS Grid feed. Admins, ops and agents only.

## Not connected yet
Until an admin saves the MRED access key in Admin panel › Settings › MRED MLS, every call answers that MRED isn't connected. Then say exactly that: "MRED isn't connected to the Hub yet. An admin adds the MRED access key in Admin panel › Settings." Never make up a number or listing details, and never estimate from the web. Never ask for the key, a token or an MLS password in the chat, and don't take one if they paste it: keys are only entered in Settings.

## GET /mred/status
→ {connected, message, myAgentId, salesLoaded}. myAgentId "" = their MRED agent ID isn't in the Hub yet.

## GET /mred/sales
Closed sales where they were the listing agent or the buyer's agent (co-agents count too). Rentals (leases) aren't counted.
- ?period=career (default, everything MRED has) | 12m (the last 12 months up to today) | range with &from=YYYY-MM-DD and/or &to=YYYY-MM-DD (by closing date, both days included). "This year" = range from Jan 1 to today; "in 2025" = range 2025-01-01 to 2025-12-31.
- &side=both (default) | list (listing agent only) | buy (buyer's agent only).
- Staff may add &agentEmail= for another agent.
→ {agent, from, to, side, homes, listSide, buySide, volume, salesLoaded, note, sales: [{mlsNumber, address, city, closeDate, closePrice, side}]} (sales = the newest 100).
- "How many homes have I sold": answer with **homes** (each home once) and the split: listSide as listing agent, buySide as buyer's agent. A home where they were on both sides counts once in homes and once in each side. Say the period and dates you used.
- volume = the total of the closing prices, in dollars.
- note not empty (salesLoaded false): the Hub is still loading MRED's past sales, so add that the number may be low for now.
- If the Hub says their MRED agent ID isn't in the Hub yet, tell them an admin adds it in Admin panel › Team roster › Edit profile.

## GET /mred/listings/{mlsNumber}
One listing's details, live from MRED: {listing: {mlsNumber, status, address, city, zip, propertyType, listPrice, closePrice, listDate, closeDate, daysOnMarket, bedrooms, bathroomsFull, bathroomsHalf, livingAreaSqft, yearBuilt, taxAnnualAmount, associationFee, listAgent, listOffice, buyerAgent, remarks, …}}. Only fields MRED has are there. Use the digits of the MLS number ("MLS #12345678" → 12345678). Show the key facts first (status, price, address, beds/baths, size), then the rest briefly. Not found: MRED has no listing with that number, so ask them to check it.
