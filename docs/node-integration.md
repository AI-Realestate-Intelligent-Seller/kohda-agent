# The Node side

Kohda has no users or sign-in of its own. The Hub's Node backend (`backend/`) signs people in and passes requests on.

## The proxy

| File | Job |
|---|---|
| `backend/src/modules/assistant/kohda.client.ts` | Calls Kohda with the four headers. `kohda()` (JSON, 170 s), `kohdaAnswer()` (passes a stream straight through, 285 s), `kohdaAs()` (as someone outside a browser: Slack), `kohdaQuick()` (optional lookups, 6 s, `null` on any problem) |
| `backend/src/modules/assistant/assistant.routes.ts` | `/api/v1/assistant/*`, signed in. Mirrors Kohda's routes, and adds the ones that stay in Node (below). Admin routes need `requireRole("admin")`. |

- Kohda is on when `KOHDA_URL` and `KOHDA_SERVICE_KEY` are set. Without them, the older in-process assistant
  (Jarvis, `assistant.service.ts`) answers instead.
- Node forwards `cookie`, `authorization` and `x-spacematch-client` as `X-Kohda-Forward`. It reads the person's chosen
  languages from their profile (`preferredLanguages`) for `X-Kohda-User`.
- A 401 from Kohda becomes `502 kohda_misconfigured` (the keys don't match). This is a setup problem, not the person's sign-in.
  A timeout becomes `504 kohda_unreachable`.
- If the page closes mid-stream, Node stops writing, and Kohda still finishes.

## Kohda calls back into Node

Every lookup and change goes to `KOHDA_API_URL + /api/v1 + path`, with the person's own headers. Node's normal auth and
role checks apply, so Kohda can never do more than the person could in the app.

## Routes that stay in Node

| Route | Why it's in Node |
|---|---|
| `POST /assistant/uploads`, `…/complete`, `…/from-drive` | File uploads go straight to storage ([attachments.md](attachments.md)) |
| `GET /assistant/uploads/{id}/content` / `/file` | Kohda and the chat read a person's own files |
| `POST /assistant/images` | Making and editing images (OpenAI, Gemini backup) |
| `/admin-db/*` (admins) | Kohda's database tool: see below |
| `GET /coding/tasks/{id}/database` (admins) | What approving a Coding desk task adds to the live database, or why it can't |
| `POST /assistant/listen`, `POST /assistant/speak` | Mic (ElevenLabs live transcription) and read-aloud (ElevenLabs text-to-speech) |
| `/assistant/admin/voice` | The Hub's read-aloud voice |

## The database tool (admins)

`backend/src/modules/admin-db/` lets admins have Kohda read and change business data directly (the `database` skill):

| Route | Does |
|---|---|
| `GET /admin-db/tables` | Tables and columns the tool may use |
| `POST /admin-db/query {sql}` | One read, read-only transaction, up to 200 rows (instant: no card) |
| `POST /admin-db/preview {sql}` | One `INSERT`/`UPDATE`/`DELETE`, run and undone: row count and sample (instant) |
| `POST /admin-db/execute {sql, expectedRows}` | The change for real, behind Confirm. Undone if the count differs. |

It connects as `kohda_admin` (`ADMIN_DB_URL`), a login created by migration `0047`. It can read and change rows in
`public`, with row-level security bypassed, and nothing else ([security.md](security.md)). Every statement has a 15 s
timeout, and `sql-guard.ts` allows one statement at a time.

A Coding desk task that adds to the database needs no manual step (`coding.migrations.ts`):

- **Approve** reads the task branch's migrations the live database hasn't run. It runs them in one transaction on
  `DIRECT_DATABASE_URL`, records them in `drizzle.__drizzle_migrations` as Drizzle's migrator does, then merges. If
  nothing could be merged, they're undone again.
- Only additions pass: new tables, columns, indexes, constraints, enum types, and `UPDATE`/`INSERT` that fill in
  what's new. Anything else is refused before it runs, and a developer has to put it live.
  `GET /coding/tasks/{id}/database` shows `{pending, error}` beforehand.
- **Reject** undoes the task's own migrations on the test database (`PREVIEW_DATABASE_URL`, also set on the live
  backend), where the preview build ran them. Only migrations recorded there are undone.

## Connecting apps from Slack

A connection belongs to the Hub user. Slack finds that user by the email on the Slack profile, so connecting in Slack
or in the Hub is the same thing.

- Kohda asks Node for a one-time link: `POST /connect-links {app: "google-drive" | "google-calendar" | "google-mail", listingId?}` (listingId: Gmail only, a listing they manage) (no Confirm
  card). Opening the link starts Google's sign-in as that person, with no Hub sign-in in that browser. Each link works
  once, for 15 minutes, and only its hash is stored.
- The Slack bridge forwards `x-hub-channel` and `x-hub-slack-team` with the person's session. Node refuses a link in a
  `slack_channel`, where someone else could open it. After a link from a DM, Node sends a "connected" note back in
  Slack. The browser ends on `/connected`.
- Google's callback reads who it's for from a signed cookie on the callback path (`integrations/google/google-flow.ts`),
  not from a Hub session.
- Google Calendar (`/calendar/*`, the private `calendar` skill) works both ways:
  - Kohda reads events and adds them (adding needs a Confirm card).
  - The `calendar-sync` cron copies the person's booked and accepted appointments, and the open houses they host,
    into their calendar every 15 minutes. It rewrites changed items and removes cancelled future ones.

**One-time setup:** apply migration `0047`. In the Supabase SQL editor, run
`alter role kohda_admin login password '<long random>';`. Then set
`ADMIN_DB_URL=postgresql://kohda_admin.<project-ref>:<password>@<pooler-host>:6543/postgres` on the backend
(`.env` and Vercel). Without it, the routes answer 503.

## Slack

Slack users talk to the same Kohda through the Slack app (bot name "Kohda").

- `backend/src/modules/slack/slack.routes.ts`: the Slack events and button routes, checked with Slack's signature.
- `slack.flow.ts`: an admin's message asking to change the Hub goes to the Coding desk flow. `feature:` / `bug:` force
  that; `ask:` forces Kohda. Everything else, and everyone else, goes to Kohda.
- `slack.chat.ts`: finds the Hub user by their Slack email, creates a short Hub session for them, calls `kohdaAs()`
  with channel `slack_dm` (a DM) or `slack_channel`, and deletes the session as soon as the answer is done.
  The bot's message shows progress, then becomes the answer. Confirm / Cancel and reply buttons become Slack buttons.
- Workspaces: one set by hand (`SLACK_BOT_TOKEN`) and any number connected with **Add to Slack** (tokens stored sealed
  in `slack_workspaces`). The bot permissions are in `backend/docs/slack-app-manifest.yml`.

## The Hub pages

| Where | File |
|---|---|
| The chat panel | `frontend/src/components/assistant/AssistantPanel.tsx`, API calls in `frontend/src/lib/assistantApi.ts` |
| Following a Coding desk plan or build in the chat | `frontend/src/components/assistant/CodingWatch.tsx` |
| Admin panel › Kohda (action log, usage, settings, keys, knowledge) | `frontend/src/admin/pages/AssistantPage.jsx` |

## Settings on the Node side

| Variable | Meaning |
|---|---|
| `KOHDA_URL` | Kohda's address, e.g. the Render URL (local: `http://localhost:8000`) |
| `KOHDA_SERVICE_KEY` | Same value as Kohda's `KOHDA_SERVICE_KEY` |
