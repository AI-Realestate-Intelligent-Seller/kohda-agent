# Standalone Kohda — Phase 5: the chat panel inside an app

An onboarded app gets Kohda as a chat panel on its own pages, for you and your team, or for **all the app's own users** ([who may use it](#who-may-use-it)). It answers questions about the app and uses the app as the signed-in person. It also offers everything Kohda has: each person's own connected apps (Gmail, Calendar, Drive, GitHub…), files, voice, images and web search, under the workspace's settings.

## How it works

1. **Settings.** Open Project › **Chat panel**. Owners and admins do the following:
   - Add the app's addresses (`https://app.example.com`) and where its API is (`/api`, or empty for the same address).
   - Make the **signing secret**. It is shown once and goes on the app's server.
   - Set **what each role may do**, then switch the panel **on**.
2. **The app adds two things.**
   - A script tag on its pages: `<script src="https://<kohda>/kohda-panel.js" data-panel="pnl_…" data-token-url="/api/kohda-token" defer></script>`.
   - One server endpoint that returns `{"token": "<JWT>"}` for the signed-in person. It is HS256, signed with the secret: `{sub, name, email, role, aud: "<publicId>", iat, exp ≤ 10 min}`. The settings page shows Express and Python versions to copy.
3. **Opening.** The script shows a chat button. On first open it loads the panel in an iframe from Kohda, gets the token from the app's endpoint, and Kohda checks it.
   - Kohda checks the signature, the audience, the expiry and the page's address.
   - The person becomes a **panel user**: a Kohda user of kind `panel`, tied to this one project.
   - The panel gets a session token, sent as a bearer token, because an iframe on another site gets no cookie.
4. **Acting in the app.** Kohda's `app_call` tool can only call the actions the person's role may use. The **app's page** makes the call, with the person's own session; the iframe asks it over `postMessage`, to the checked address only.
   - **Reads** run at once, with no card.
   - **Changes** show a Confirm card first.
   - The app's backend still checks every call as it always does. Kohda's switches can only narrow that, never widen it.
5. **Connecting apps.** A panel user's Connect button opens a **popup**, because Google and GitHub sign-in can't run in an iframe. The link carries a signed 10-minute ticket, since the popup has no cookie. When it's done, the popup tells the panel and closes.

## Who may use it

One switch per project: **Allow other users to use Kohda in this project**. It is asked when you onboard, and sits in Project › **Chat panel** afterwards. Only owners and admins can change it.

| | Who can use the chat in the app |
|---|---|
| **Off** (new projects) | Members of the project's workspace who also have an account in the app, matched by email. The person who onboarded it is one of them. |
| **On** | Everyone who can sign in to the app. They need no invite and never join the workspace. |

- With it off, nobody else sees the chat button. Kohda checks again on every request, in Slack too. So switching it off, or removing a member, stops their chat at once. The button itself can take up to 5 minutes to follow, because browsers keep the last answer that long.
- The email must be verified: the app's server or its sign-in service vouches for it. When only the page knows it (Clerk's tokens carry none by default), the member types a 6-digit code from their inbox, once.
- Nothing is kept of someone who isn't let in.
- Apps that were already switched on when this was added stay open to all their users. An app that connects itself (`standalone-app-pack.md`) starts open, because its own admin decides who sees the chat.
- Code: `panel/access.py`, `cloud.project_panels.open_to_users` (migration `0028`), and `POST /panel/{publicId}/access` for the button.

## Size and colours

- The chat opens at 480 × 720. The top bar has **Maximize** (nearly the whole window, with past chats on the left) and **Minimize** (back to the chat button; the chat is kept). The size is remembered in that browser. On phones the chat fills the screen.
- The chat button and the panel use the app's own colours and font. Kohda reads them from the app's code and saves them as soon as onboarding has downloaded it, before the profile is written (migration `0014_project_colours`). Each new onboarding run updates them. Projects onboarded earlier use the colours in their approved profile.
- The panel is light or dark like the app's page, and follows the app's own switch. An app with one theme keeps it. When no colours were found, the panel uses Kohda's own.
- `data-color` on the script tag still sets the button's colour by hand.
- All of this is in `kohda-panel.js` and the panel's pages, which Kohda serves. Apps that already have the chatbot need no code change.

## Roles

- **Learned in onboarding.** Each endpoint records the roles its code allows, from guards like `requireRole("admin")`, `@Roles(...)`, `requireAdmin`, `is_staff` or `IsAdminUser`. Claude adds the ones the plain code misses.
- **Settings.** Each action that is on (switched on in the review, not blocked) gets a switch per role. With no choice made, an action follows what was learned: no roles learned means anyone signed in may use it.
- **The token.** The token's `role` decides which actions that person gets.
- **Never workspace roles.** A panel user's role shows inside Kohda as `app:<role>`, so it can never be mistaken for the workspace's owner or admin.

## What a panel user can't reach

The workspace's projects, members, settings, the coding desk, and the code tools. Their chats, files and connections are their own, inside this project's panel. Owners see **usage counts only**: people, chats, messages and changes per day. They never see the conversations.

## Storage

Migration `0008_panel.sql`:
- **`cloud.users`:** new columns `kind`, `panel_project_id`, `external_id` and `app_role`. The email index now applies to members only, so an app user never matches or blocks a Kohda account.
- **`cloud.project_panels`:** settings, plus the secret, encrypted with pgcrypto under `KOHDA_TOKEN_KEY`.
- **`cloud.panel_usage`** and **`cloud.panel_seen`:** the counts.

RLS is on for all of them.

## Setup steps

1. Apply the migrations: `uv run kohda-cloud migrate`.
2. `KOHDA_TOKEN_KEY` must be set (it already is for connections). No other new keys are needed.
3. Deploy the web app: it serves `kohda-panel.js` and the `/panel/*` pages. Then open an approved project, fill in **Chat panel**, add the script tag and the token endpoint to the app, and switch it on.

## Add the chatbot

Onboarding does not add the chatbot by itself. On an approved project, owners and admins see **Add the chatbot**. It is one click. Nothing is asked, and nothing has to be set up in the app's hosting.

- Kohda starts a coding desk task on the repo. The task reads the code and works out everything itself: where the pages are, how they call the API, and how sign-in works.
- It adds the script tag and two small routes, `/api/kohda-panel/token` and `/api/kohda-panel/verify`. The token is signed with a key made from a secret the app already has (its auth or session secret, else its database URL). So no new setting is needed.
- Kohda checks each sign-in by asking the app's own `/verify` route. It only asks addresses the owner allowed.
- The task follows the usual desk steps: plan, build, preview, Approve. When its pull request is merged, the panel switches on.
- Kohda finds the app's addresses by itself: from the task's summary, the repo's website field on GitHub, and its production deploys.
- If the chat is opened on an address Kohda didn't find, the owner sees "Someone opened the chat on … Is this your app?" with **Yes, allow it** and **No**.

The old way (a signing secret in `KOHDA_PANEL_SECRET`, filled in by hand) still works. It sits under **Set it up by hand (for developers)**.

One install task runs at a time per project.

## The short way: hosted sign-in

Many apps sign people in with Clerk, Auth0, Supabase or Firebase. For these, "Add the chatbot" changes only the frontend: the script tag, plus a small token function that hands over the person's own session token from the service's SDK.

- Kohda checks that token with the service's public keys (RS256 or ES256), in plain Python. No crypto package and no app server change are needed.
- One sign-in service is trusted per panel. It comes from the install task when the code shows it. Otherwise the first valid sign-in sets it. The owner sees it under **Chat panel** and can press **Not yours? Reset**.
- Clerk tokens carry the site that asked for them (`azp`). It must be one of the app's allowed addresses.
- Supabase projects still on a shared JWT secret can't use this. They need signing keys (Supabase › Project settings › JWT keys).
- Clerk tokens have no name or email by default, so the page's name and email are shown for the person. They are display only.

## What the chat may do in the app

The app's changes start **on**. Each one still needs **Confirm** in the chat, and it runs with the person's own sign-in, so the app's own permission checks apply. Deletes and blocked endpoints stay off. The owner can switch any action off in the project's review (Endpoints tab).

Two options sit at the top of that list, and each asks first in a confirm dialog:
- **Allow deletes and blocked actions** switches deletes on, and lets the owner switch blocked actions on too. Turning it off switches all of them off again.
- **Turn all on** switches on every read and change. While deletes are allowed, it also switches on every delete and every blocked action.

## Code changes from inside the app (owners only)

The owner's choice: only a workspace owner or admin may ask the app's chat to change the app itself (its pages, design, features, or adding something like Google sign-in to its code). Everyone else is told only the owner can ask for that.

- Kohda recognises them by a **verified email**: one the app's server signed or checked (its token routes or panel secret), or one the sign-in service put in its token. The email the page shows is never enough by itself.
- **When only the page knows the email** (Clerk's tokens carry none by default), the chat checks it once. If that email is an owner's or admin's, Kohda emails it a 6-digit code, the person types it in the chat, and Kohda goes on with the change they asked for. After that it remembers this app account. A code works for 15 minutes and five tries.
- That email must belong to an owner or admin of the Kohda workspace. Invite your app email as an admin if it differs from your Kohda sign-in.
- They then get the coding desk tools (start, decide, status) and the project's code search in the app's chat. Each step still has a Confirm card, and the task runs as their Kohda account, with their GitHub, exactly like the coding desk in Kohda.
- **GitHub is connected once, in Kohda.** The owner's chat in the app uses that connection and never asks for it again. If the owner has none, or GitHub stopped accepting it, the chat shows one Connect button, and it connects their Kohda account.
- If the chat doesn't recognise the owner, it says why (no email, or an email that isn't an owner's or admin's) and how to fix it. It doesn't offer GitHub, because that wouldn't help.
- The task's **live card** shows in the app's chat, with its progress, **Open preview** and **Approve and merge**, so the owner never has to open Kohda. The card's routes check the verified email again on every request, and reach only this app's project.
- Connecting their own accounts (Gmail, Google Calendar, Drive…) works for every app user, as before: connect_account opens the sign-in in a popup.
- Migration `0011_verified_app_emails` adds `email_verified` to `cloud.users`.

## Files, Back and Stop

- **Files:** the panel has no cookie, so it fetches pictures, previews and downloads with its own session (`web/src/features/files/fileSrc.ts`, `fileContent.tsx`). A link Kohda writes to a file from the chat opens that file (`web/src/features/chat/links.ts`). A page path such as `/orders` opens the app's page.
- **Back:** the arrow in the top bar goes from a chat to the start. In a file opened from the chat, Back returns to the chat.
- **Stop:** while Kohda answers, Stop takes the place of Send (`POST /threads/{id}/stop`). The words so far stay in the chat. Making a picture stops at once, though the image service may still charge for it. Any other change the person confirmed runs to its end first, and changes still waiting behind it don't run. A coding task has its own **Stop this task** button on its card, for the owner and admins.
- Stop reaches answers running in the same Kohda process. With more than one Kohda server, it would need a shared signal.

## The app's database

An owner or admin can connect the app's own Postgres on the project's page, under **Database**. They can then ask about its data here too, once the chat recognises them by a verified email. Other app users never can. See `standalone-project-database.md`.

## Code map

- **Backend:**
  - `src/kohda/panel/`: `tokens.py` (JWT check), `repository.py`, and `service.py` (actions per role, the panel prompt, the app_call check).
  - `cloud/routes/panel.py`: the session and settings routes.
  - Bearer sessions and panel users in `cloud/security.py`.
  - Tickets in `cloud/connections.py` and `routes/connections.py`.
  - `/auth/me` and the popup's callback in `routes/auth.py`.
  - Wired into `chat/service.py` (pending app calls, confirm with results) and `graph/builder.py`.
  - Learned roles in `projects/extractors/__init__.py` and `profile.py`.
- **Web:**
  - `public/kohda-panel.js`: the script tag.
  - `src/lib/panel.ts`: bearer session and bridge. `src/lib/panelColours.ts`: the app's colours as CSS variables.
  - `features/panel/`: the boot page, the popup's last page, and settings.
  - Auto-run reads in `ChatPage.tsx` and `chatSlice.ts`; chats-only sidebar.
- **Tests:**
  - `tests/projects/test_panel.py`: end to end.
  - The Postgres part is in `test_projects_postgres.py`.

## Not yet

- Pictures in a panel chat (uploaded or made) don't show: image links still use the cookie.
- The app's font shows only when the person's device has it, or it is Inter. Kohda doesn't load the app's font files.
- The session lasts 12 hours. After that, reloading the page opens a new one.
- Server-to-server calls (Slack, jobs, reads without the page open), from the plan's optional part.
