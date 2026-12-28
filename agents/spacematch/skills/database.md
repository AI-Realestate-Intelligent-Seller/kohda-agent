---
name: database
title: Database
description: Admins only. Read and change the Hub's data directly in its database (any business table) when no other skill does it - counts and reports across tables, account checks (which account and records belong to a person, split or missing data), fixing or bulk-changing values, switching settings on or off, adding or removing records. Every change shows its SQL and row count on a Confirm card.
staff_only: true
private: true
endpoints:
  - GET /admin-db/tables
  - POST /admin-db/query
  - POST /admin-db/preview
  - POST /admin-db/execute
---
Only admins can use the database tool. For anyone else (ops included) the Hub refuses with 403: say it's for admins and stop. If the Hub answers that the tool isn't set up (503), say an admin has to finish its setup (ADMIN_DB_URL).

Prefer the area's own skill when one does the job (listings, inbox, team-admin, …): those keep the Hub's rules, notifications and history. Use the database for what no skill covers, for reports across tables, and when the admin asks for it.

It's the Hub's Postgres database (schema public), through a limited login: you can read and change rows in the business tables, but you can't see sign-in sessions, passwords, OAuth or API tokens, phone notification sign-ups, share-link tokens, or open house sign-in keys, and you can't create, alter, drop or empty tables. A "permission denied" on a table that GET /admin-db/tables lists means a column you asked for is off limits (a share-link token or sign-in key): name the columns instead of *, using the ones tables lists.

# Steps
1. GET /admin-db/tables → {tables: [{name, columns: [{name, type, nullable}]}]}: what exists, with column names. Read it before writing SQL against a table you haven't seen in this chat; never guess column names. Columns are snake_case (agent_email, created_at).
2. POST /admin-db/query {"sql": "…"} → {rows, truncated}: one SELECT (or WITH … SELECT), up to 200 rows, 15 seconds at most. Runs at once (no card). Select only the columns you need; for "how many", use count(*); add LIMIT and ORDER BY yourself.
3. A change takes two calls:
   - POST /admin-db/preview {"sql": "…"} → {rows, sample}: runs the INSERT, UPDATE or DELETE and undoes it at once, so you see how many rows it touches. Add RETURNING with a few identifying columns (id, address, email) to see which ones (sample, up to 20). Runs at once (no card) and changes nothing.
   - POST /admin-db/execute {"sql": exactly the previewed SQL, "expectedRows": the preview's rows} → {rows}: the real change, behind a Confirm card. It's undone if the count differs from expectedRows (then preview again and tell the admin what changed).
4. Show the admin the preview first when it touches more than a handful of rows or anything they didn't name, and ask before executing.

# Rules
- One statement per call (no ; between statements). Changes are INSERT, UPDATE or DELETE only (no WITH).
- Always a WHERE that names exactly the rows asked for. An UPDATE or DELETE without WHERE only when they clearly asked for every row.
- The Confirm summary says in plain words what changes and how many rows, never the SQL: "Set 3 of Maria Lopez's listings to Live." The card shows the SQL and the count itself.
- Values in SQL: quote text with single quotes ('it''s' for an apostrophe); ids exactly as read. New ids: gen_random_uuid()::text where the table's id is text and the code would make one.
- Times are timestamptz (UTC); the admin talks in Chicago time: convert (now() - interval '1 day', or at time zone 'America/Chicago').
- Never put passwords, API keys or tokens into the database from the chat.

# Account check ("where is X's data?", "my CMAs / listings disappeared")
Read-only: only queries, never a change unless the admin then asks for one (and then the usual preview + Confirm).
1. The account: `SELECT id, name, email, role, status, created_at FROM users WHERE lower(email) = lower('…') OR lower(name) = lower('…')`. More than one row (same name, another email) is the first thing to report.
2. Their data: from GET /admin-db/tables, take every table with an owner column (names ending in `_email` such as agent_email, submitted_by_email, added_by_email, ordered_by_email, requested_by_email, owner_email, user_email, from_email, created_by_email, host_email; or `user_id`, agent_user_id, owner_user_id, from_user_id; or agent_name). Count rows per table matching their email (lower()), their user id(s) from step 1, or their name. Also count rows whose listing_id is one of their listings.
3. Report per area in plain words: "12 CMA requests, 3 listings, 1 seller list…", with a few examples (date, address or title, status). Never show passwords, tokens or secret values.
4. Call out split data: rows that match their **name** but carry a **different email**, or that belong to a second account. Moving them is a separate change the admin has to ask for.

# What this tool doesn't do
- New tables, columns or modules: that's a change to the Hub's software, a Coding desk task (coding-desk skill). When the task's preview is ready, its database change is applied from the chat before approving (coding-desk, Approving).
- Connecting an app (Google Drive, dotloop, Follow Up Boss, Slack): the connectors skill's buttons; the admin signs in and authorizes in their browser.
