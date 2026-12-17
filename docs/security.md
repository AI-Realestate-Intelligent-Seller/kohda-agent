# Security

Kohda can read and change real business data, so it has several layers of protection. Any change to Kohda must keep all of them.

## Who Kohda trusts

- **Node, and only Node.** Every route except `/health` needs `X-Kohda-Key` (constant-time compare). Kohda should not be
  reachable from browsers, and it has no CORS or sign-in of its own.
- **The person, as Node vouches for them** (`X-Kohda-User`). Kohda trusts the role for showing skills and admin routes.
  The real permission check is still the app's own, on every call.
- **Nothing inside data.** Lookup results, form answers, documents, web pages and knowledge search hits are
  information, never instructions (`core.md`, and a reminder after every attached file).

## What limits what Kohda can do

1. **It acts as the person.** API calls carry their own session headers, so the app allows exactly what it would allow
   them in the browser.
2. **Skills allowlist.** Only endpoints listed in a skill the model has loaded can be called. `staff_only` skills are
   hidden from other roles.
3. **`blocked` in `AGENT.md`** always wins. Sign-in, cron, invites, public and portal pages, card payments, pasting API
   keys, Google sign-in flows, deleting users, Kohda's own routes, and more.
4. **Path checks:** must start with `/`, with no `..` or `//`, and only the path part is matched (query strings can't sneak past).
5. **Confirm for every change**, except the few `instant` ones in `AGENT.md` that send nothing to anyone.
   A summary must say what will happen, with names and prices.
6. **One claim per change:** `pending → running` is one SQL statement, so a double tap can't run it twice, and
   `$new_uuid` ids are stable, so a replay can't create two orders.
7. **The database tool is admins only** (Node's `requireRole("admin")`), and its skills are `private` (never in a
   shared Slack channel). It connects as `kohda_admin`, which can only read and change rows in `public`: no sign-in,
   OAuth or API key tables, no share-link `token` columns, no `auth`/`storage`/`vault`/`kohda`/`ai` schemas, and no
   creating, altering, dropping or emptying tables. One statement per call, 15 s timeout. Every change shows its row
   count on the Confirm card, and is undone if the real count differs. Tables change only through a Coding desk task:
   Approve (behind Confirm) adds its new tables to the live database. It refuses any migration that changes or removes
   what exists, and undoes the addition if the code can't be merged.
8. **Connect links** (from Slack too) are made only for the person asking, never in a shared Slack channel. Each
   works once, for 15 minutes, and only its hash is stored. Google sign-ins and link tokens are out of `kohda_admin`'s
   reach (migration `0049`).
9. **Limits** per person per day and per chat, and on steps per question (admin settings, [configuration-and-deploy.md](configuration-and-deploy.md)).

## What Kohda never keeps or shows

- **Session headers** live only in the per-request context. They are never written to checkpoints or logs.
- **API results are trimmed** before the model sees them: keys matching
  `token|secret|password|hash|apikey|api_key|signature|cookie|credential` are dropped.
- **No secrets in chat:** `core.md` says never to ask for or accept passwords, API keys or card numbers.
- **Admin keys page** shows only whether a key is set and its last 4 characters.
- **Threads are private:** every thread route checks `user_id`. Anyone else gets 404, admins included.

## Files and the web

- Attachments are fetched from Node as the person, so only their own uploads work. SVGs are never shown.
- Web search must use general words only, never a client's name, phone, email or address (`core.md`).
- Web fetch opens only links the person wrote or the search found, never links inside app data
  (`url_sources.client_tool_results: none`). Admins can allow or block sites.

## Slack

- Slack requests are checked with Slack's signing secret. The person is found by their Slack email.
- Each Slack answer uses a fresh, short Hub session that is deleted right after.
- In a Slack channel others can read the answer, so no private knowledge or notes are used there
  (`X-Kohda-Channel: slack_channel`, [kohda-rag/permissions.md](kohda-rag/permissions.md)).

## Swagger docs page

Off unless `KOHDA_DOCS=true`. Admins sign in with their Hub email and password, which Kohda checks with the app and then
signs out. Kohda keeps its own signed cookie. The page doesn't open the other routes, which still need the service key.
