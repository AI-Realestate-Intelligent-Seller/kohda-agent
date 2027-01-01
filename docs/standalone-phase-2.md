# Standalone Kohda — Phase 2: connectors

Each person connects their own apps, per workspace, **each on its own**: Gmail, Google Calendar, Google Drive, GitHub, Follow Up Boss, Lofty, Lob and dotloop. Kohda then uses them in chat. The Hub's other apps (connectMLS, ShowingTime, reZEN, Zenlist, Giraffe360, Canva, Crexi, CoStar) are listed under **Coming soon**: Kohda has no service for them yet, the same as the Hub, which only links to them.

## What it can do

| App | Google permissions it asks for | Reads (no Confirm) | Changes (needs Confirm) |
|---|---|---|---|
| Gmail | `gmail.readonly`, `gmail.compose` | Search and read email | Write a **draft**; **send** an email (or a reply) |
| Google Calendar | `calendar.events` | Events | Add, change or delete an event |
| Google Drive | `drive` | Search and read files (Docs/Sheets/Slides exported as text, other files through the file reader) | Create a Doc, Sheet or text file; rename one, or replace its content. No deletes |
| Follow Up Boss | the person's API key (Admin › API) | People, notes, tasks, events, texts, calls, deals, smart lists | Add a lead (`POST /events`, like the Hub's lead copy); add or change notes and tasks; update a person; add an appointment |
| Lofty | the person's Open API key | Leads, members | Add or update a lead; add or change a note; add a task or appointment |
| Lob | the person's own secret keys: test, and live if they want real mail | A free proof (test key), what was sent and where it is | Print and mail one postcard or one-page letter (live key; Lob bills them) |
| dotloop | dotloop OAuth (Kohda's own dotloop API client) | Account, profiles, loops, details, participants, task lists, contacts | Create or change a loop and its details; add a participant; add or change a contact. The dotloop API client needs `loop:write` and `contact:write` |
| Outlook Mail, Outlook Calendar, OneDrive | Microsoft Graph (see [microsoft-connections.md](microsoft-connections.md)) | Email, events, files | Draft or send an email; add, change or delete an event; create or change text files |
| GitHub | `repo read:org read:user` | Repos, files, issues, pull requests, commits, branches, search: through an allow-list of paths | Open, change or comment on issues. Code changes stay with the coding desk |

GitHub OAuth has no read-only scope for private repos, so it asks for `repo read:org read:user`. Kohda's tools change only issues and comments.

**How changes stay safe**

- Every change waits for Confirm. The card shows the account and every field, and all of an email's words.
- Follow Up Boss, Lofty, dotloop and GitHub take only the named actions in their `ACTIONS` list (`connectors/rest.py`). None of them deletes.
- To change or delete an event, or change a file, Kohda checks first that its name is the one on the card. If not, nothing happens.
- If a service doesn't answer in time, Kohda says the change may or may not have gone through. It doesn't repeat it.
- **Follow-up emails** (Gmail): a few emails to one person, by default on days 1, 3, 7 and 14, approved together on one Confirm card. They go out by themselves, in one conversation. Before each follow-up Kohda looks in Gmail, and a reply, a bounce or an unsubscribe ends it. An out-of-office answer doesn't. Every email has an unsubscribe link (`{KOHDA_PUBLIC_URL}/unsubscribe/…`, so only a Kohda with a public https address sends them); who unsubscribes gets none from anyone in the workspace. When Gmail is disconnected the emails wait, and are dropped after a week. Code: `sequences/`, migration `0032_email_sequences.sql`.
- Connecting Gmail is refused for a Google account without a Gmail inbox.
- People who connected Google Drive or OneDrive before this must connect it again before Kohda can write there. Reading keeps working.

## How connecting works

- **Key apps (Follow Up Boss, Lofty, Lob):** Connect opens a form under the row. Kohda checks the key with the service (Follow Up Boss `GET /identity`, Lofty `GET /v1.0/members`) before keeping it, encrypted, like a token. From chat, the Connect button opens Settings with that form open (`?connect=lofty`).
- **Lob** takes two keys: the test key, and an optional live key. With only the test key Kohda makes proofs and never offers to mail. Kohda lays out the card or letter from plain text, so the Confirm card shows the words that get printed. If Lob doesn't answer, Kohda tries once more with the same idempotency key, so nobody gets two cards. Needs migration `0025_lob.sql`.
- **dotloop:** its own OAuth app. Redirect URI `{KOHDA_PUBLIC_URL}/auth/dotloop/callback`, which is only for connecting (never for sign-in). It shows "Not set up on this Kohda" until `KOHDA_DOTLOOP_CLIENT_ID`/`SECRET` are set. Its tokens refresh themselves, and disconnecting revokes its approval.

- From **Settings › Connections**, or from chat: Kohda offers a **Connect** button when you ask for something it can't reach yet.
- It reuses the sign-in OAuth apps and the same callback (`/auth/{provider}/callback`). The signed state carries `connect`, the app and the user, so **no new redirect URIs** are needed.
- Each Google app asks only for its own permissions. They ask for offline access: access tokens refresh by themselves, and a 401 triggers one refresh and a retry.
- After connecting, you land back where you started, with `?connected=gmail` (or `?connect_error=…`). A toast shows the result.
- When you disconnect, Kohda deletes its copy of the access. It doesn't revoke at Google, because that drops Kohda's whole Google grant and would cut off your other Google apps. To remove Kohda completely, use your Google account's third-party access page.
- Home ideas list a prompt for each connected app first.

## Several Google accounts

- Gmail, Google Calendar and Google Drive can each have more than one account: **Add account** in Settings › Connections, or ask in chat. Google's screen lets the person pick which one. The other apps keep one account.
- Each app has its own **default** (the first one connected, until they choose another). If the default is disconnected, the oldest one left takes over.
- With two or more accounts, Kohda can look in any of them and says where it found things. If the person doesn't say which, it looks in each.
- A change (an event, a draft) is tied to one account before Confirm, and the card shows it. If they don't say which, it's the default. If that account is disconnected before Confirm, nothing is written.

## Storage

- Migrations `0004_connections.sql` (the table) and `0005_connection_apps.sql` (one row per app: `gmail`, `google_calendar`, `google_drive`, `github`, `followupboss`, `lofty`, `dotloop`; an old `google` row is split into the three Google apps): `cloud.connections`, with RLS on.
- Migration `0016_several_accounts.sql`: one row per app **and account**, with `is_default`. Existing connections stay, each as its app's default.
- Tokens are encrypted with **pgcrypto** (`pgp_sym_encrypt`, extension in the `extensions` schema), using `KOHDA_TOKEN_KEY`. If that key is lost, people have to reconnect.

## Setup steps

1. Apply the migrations: `uv run kohda-cloud migrate` (up to 0016 on a database that has the older ones; the server won't start while it's pending).
2. `KOHDA_TOKEN_KEY` is already in `.env.cloud`. Put the **same value** on Render, along with `KOHDA_OPENAI_API_KEY`.
3. Google Cloud console (same project as sign-in):
   - Enable the **Google Calendar API**, the **Gmail API** and the **Google Drive API**.
   - OAuth consent screen › Data access: add `calendar.events`, `gmail.readonly`, `gmail.compose` and `drive.readonly`.
   - Stay in Testing with test users. Gmail scopes are "restricted", so going public later needs Google's verification.
4. GitHub OAuth app: nothing new. Follow Up Boss, Lofty and Lob: nothing to set up (each person pastes their own key).
5. dotloop (optional, once dotloop approves the API client; the Hub's dotloop keys are empty too): in dotloop's developer portal, add the redirect URIs `http://localhost:8010/auth/dotloop/callback` and `https://<vercel-app>/api/auth/dotloop/callback`. Then set `KOHDA_DOTLOOP_CLIENT_ID` and `KOHDA_DOTLOOP_CLIENT_SECRET` in `.env.cloud` and on Render.
6. Restart the server.

## Code map

- Backend:
  - `cloud/connections.py`: scopes, connect links, token exchange and refresh.
  - `cloud/routes/connections.py`: start, list, default account and disconnect.
  - `routes/auth.py`: the callback branch.
  - `connectors/`: `google.py`, `github.py`, `followupboss.py`, `lofty.py`, `lob.py`, `dotloop.py`, `http.py` and the tool list in `__init__.py`.
  - Wired into `graph/builder.py`, `chat/service.py` and `chat/presenter.py`.
- Web:
  - `features/connections/`: card (key form, coming-soon list), icons (`public/apps/`, copied from the Hub), API and the connected toast.
  - `features/home/useIdeas.ts`.
  - Connect buttons in `MessageButtons.tsx` open in the same tab.
- Tests:
  - `tests/cloud/test_cloud.py`: the connect flow and the GitHub allow-list.
  - `tests/cloud/test_cloud_postgres.py`: encryption.
  - `web/src/features/connections/ConnectionsCard.test.tsx`.
