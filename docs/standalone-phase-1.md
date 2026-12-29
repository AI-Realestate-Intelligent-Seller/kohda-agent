# Standalone Kohda: Phase 1 (foundation)

Branch `standalone-kohda`. Plan: [standalone-kohda-plan.md](standalone-kohda-plan.md).

## Built

| Step | What | Where |
|---|---|---|
| 1 | `KOHDA_MODE=hub\|cloud`; cloud settings; hub mode unchanged | `core/config.py`, `main.py` |
| 1 | Agent folders without an app API (no skill tools, own `CORE.md`); the general assistant | `agent_folder/skills.py`, `graph/tools.py`, `agents/kohda/` |
| 2 | `cloud` schema: users, identities, sessions, workspaces, members; `uv run kohda-cloud migrate` | `cloud/migrations/`, `cloud/migrate.py`, `cloud/cli.py` |
| 3 | Sign-in with Google and GitHub (OAuth code flow, signed state, httpOnly session cookie) | `cloud/oauth.py`, `cloud/tokens.py`, `cloud/routes/auth.py` |
| 4 | Workspaces: list, create, read, rename (owner/admin), members | `cloud/routes/workspaces.py`, `cloud/repository.py` |
| 5 | Chat per workspace: every chat route runs as the workspace member (`X-Kohda-Workspace`); Hub-wide admin routes off | `cloud/security.py`, `cloud/app.py` |
| 6 | Web app: sign-in, welcome, workspace switcher, Home with prompt ideas, streaming chat, Confirm card, settings, themes | `web/` |
| 7 | Files: uploads kept in `cloud.uploads` (20 MB a file, 300 MB a workspace); Kohda's own files saved there too; `/uploads` routes | `storage/uploads.py`, `cloud/uploads.py`, `cloud/routes/uploads.py`, migration 0002 |
| 7 | Composer: attach by paperclip, drag and drop or paste, with upload progress; mic dictation; voice-chat button | `web/src/features/chat/Composer.tsx`, `features/files/` |
| 7 | Voice: the mic records 16 kHz WAV, Gemini writes it out (`POST /voice/transcribe`); ElevenLabs reads answers aloud (`POST /voice/speak`). Keys `KOHDA_GEMINI_API_KEY`, `KOHDA_ELEVENLABS_API_KEY`; 150 calls per person an hour. Without a key, that part uses the browser's own speech | `cloud/voice.py`, `cloud/routes/voice.py`, `web/src/hooks/useRecorder.ts`, `useVoiceInput.ts`, `useSpeaker.ts` |
| 7 | Voice mode, like the Hub's: a full screen over the page with Kohda's animated figure (listening, thinking, speaking), what it's doing, the language chip, a spoken hello once a session, "yes"/"cancel" for a Confirm card, mute / Go to chat / End; pauses after 3 quiet turns or at the daily limit | `web/src/features/voice/VoiceChat.tsx`, `components/kohda/` |
| 7 | Languages: the mic takes any language (Auto) or one picked (34, remembered on the device) as a hint to Gemini, which keeps each language's own letters and mixed-in English. Answers in scripts Flash v2.5 can't speak (Urdu, Bengali, Thai…) are read by Eleven v3 | `cloud/voice.py`, `web/src/lib/languages.ts` |
| 7 | Chat in the Hub's look: Kohda's face by each answer, "Working on your request…" with steps, Read aloud / Stop per answer, read every answer aloud (on by default), New chat, questions left today. Read aloud in the Hub's voice ("Hub voice", the Michael sample: `KOHDA_ELEVENLABS_VOICE_ID`) | `web/src/features/chat/`, `features/voice/ReadAloudProvider.tsx` |
| 7 | Files panel: "Files" button in the chat header; this chat's files (made by Kohda / attached) and all workspace files; preview of pictures, PDFs, text, audio, video; download | `web/src/features/files/FilesPanel.tsx` |
| 8 | Invites by email (the Hub's Hostinger SMTP; `KOHDA_MAIL_MODE=off` gives the inviter the link to copy instead). Owner or admins invite; only the owner invites admins; 7-day links; a new invite to the same email replaces the open one; accepting needs that email signed in | `cloud/routes/invites.py`, `cloud/mail.py`, `web/src/features/invites/` (`/join/:token`) |
| 8 | Roles: the owner makes members admins and back; the owner removes anyone, admins remove members, anyone but the owner can leave | `cloud/routes/workspaces.py`, `web/src/features/settings/MembersCard.tsx` |
| 8 | Workspace settings (Settings › Kohda): web search, reading web pages, running code, voice, messages per person per day, messages per chat. New workspaces: all on, no limits. They replace the `KOHDA_*` limits for that workspace's chats; voice off turns the mic and read-aloud over to the browser | `cloud/settings.py`, `chat/rules.py` (`use_workspace_rules`), `web/src/features/settings/KohdaSettingsCard.tsx` |
| 8 | Migration `0003_invites_settings` (`cloud.invites`, `cloud.workspaces.settings`). The server won't start while a migration is pending | `cloud/migrations/`, `cloud/repository.py` (`ready`) |
| 8 | Code-splitting: each page and voice mode load on first use; the framework sits in its own cached chunks | `web/src/app/router.tsx`, `web/vite.config.ts` |
| 8 | Making and editing images, like the Hub's: the `make_image` tool → a Confirm card → OpenAI `gpt-image-2` (Gemini as the backup when OpenAI can't, never after a refusal) → saved as the person's file and shown under the reply. Workspace switch "Make images" (on by default) | `attachments/image_maker.py`, `graph/builder.py`, `chat/presenter.py` |
| 8 | Deploy config: `kohda-cloud` service in `render.yaml`; `web/vercel.json` | see "Deploying" below |

Tests: `uv run pytest` (cloud tests in `tests/cloud/`; the Postgres one runs with `KOHDA_CLOUD_TEST_DATABASE_URL`),
`cd web && npm test`.

## Signing up and the welcome questions

- **Sign up** (`/sign-up`): first name, last name, email, password and the terms, then a 6-digit code by email. The account is made only once the code is right. An email that already signs in with Google or GitHub is the same person.
- **Sign in** with email and password, Google or GitHub. **Forgot password** emails a code; a new password ends every other session.
- **Limits:** a code works for 15 minutes and 5 tries, 5 codes an hour per address, 10 wrong passwords in 15 minutes.
- **Welcome** (`/welcome`): role and comfort with code, industry, goals, apps, workspace name and team size, then a plan. People who come from an invite skip the workspace step. Only the terms and the workspace name are required.
- **What the answers do:** Home shows "Your first steps" and matching prompt ideas, and Kohda sees the answers in chat (not in app panels or shared Slack channels).
- **Terms** (`/terms`): when they change, change `TERMS_VERSION` in `cloud/models.py`. Have them checked by a lawyer before outside teams join.
- **Locally with mail off**, the code is written in Kohda's log.
- Migration `0013_sign_up`. Code: `cloud/passwords.py`, `cloud/routes/email_sign_in.py`, `cloud/routes/onboarding.py`, `web/src/features/auth/`, `web/src/features/onboarding/`, `web/src/features/legal/`.

## How chats are kept per workspace

The engine (graph, store, limits, notes) is unchanged. In cloud mode the Caller's id is `<workspace id>:<user id>`,
so threads, usage, daily limits and notes are per person per workspace. The saved-rules row (`kohda.settings`) and
the Hub admin pages are global, so cloud mode leaves the admin routes out and uses the `.env` limits for now.

## Still to do in Phase 1

- Design pass on the web app (visual direction, empty states, mobile check).
- Deploying (the account steps below).

## Settings and running it

Standalone Kohda reads only `kohda/.env.cloud` (template: `.env.cloud.example`); the Hub's Kohda keeps `kohda/.env`.
`uv run kohda-cloud …` picks `.env.cloud` by itself; anything else can set `KOHDA_ENV_FILE=.env.cloud`.

```bash
uv run kohda-cloud migrate          # the cloud schema in .env.cloud's database
uv run kohda-cloud serve --reload   # Kohda on :8010
cd web && npm run dev   # http://localhost:5174
```

## What you need to set up

1. ~~A new Supabase project~~ done 2026-12-23 (`akpknxt…`); 0001 and 0002 applied; **0003_invites_settings not yet**
   (`uv run kohda-cloud migrate`).
2. Google OAuth client (web application; scopes openid, email, profile). Local redirect URI:
   `http://localhost:5174/api/auth/google/callback`.
3. GitHub OAuth app. Local callback: `http://localhost:5174/api/auth/github/callback`.
4. `KOHDA_SESSION_SECRET` (`openssl rand -hex 32`).

## Deploying

No custom domain for now: the web app is on Vercel (`https://<project>.vercel.app`), and Vercel forwards `/api/*` to
the `kohda-cloud` Render service (`web/vercel.json`), the same way Vite does locally. The browser only ever talks to the
Vercel address, so the sign-in cookie works without a shared domain. The Render service is on the free plan for now
(it sleeps when idle; the first request after a sleep waits ~30-60 s).

1. **Migrate:** `uv run kohda-cloud migrate` (production uses the same Supabase as local). The service won't start while
   a migration is pending.
2. **Push** branch `standalone-kohda` to GitHub (`kohda-agent`).
3. **Render** › New › Web Service › the `kohda-agent` repo, branch `standalone-kohda`, runtime Docker, name
   `kohda-cloud`, free plan, health check path `/health`. Create it as its own service (not through the Blueprint), so
   the Hub's `kohda` service isn't touched. Environment: the `kohda-cloud` list in `render.yaml`, with values from
   `.env.cloud`, except: `KOHDA_ENV=production`, a new `KOHDA_SESSION_SECRET` (`openssl rand -hex 32`), and
   `KOHDA_WEB_URL` / `KOHDA_PUBLIC_URL` from step 5. Note the service's address (`https://kohda-cloud….onrender.com`).
4. If Render's address isn't `https://kohda-agent.onrender.com` (this service's), change the `/api` destination in `web/vercel.json`.
5. **Vercel** › Add New › Project › the `kohda-agent` repo, root directory `web`, production branch
   `standalone-kohda`. No environment variables are needed (the app calls `/api`). Note the address, then set on Render
   `KOHDA_WEB_URL=https://<project>.vercel.app` and `KOHDA_PUBLIC_URL=https://<project>.vercel.app/api`.
6. **Google sign-in** (Google Cloud › Credentials › the OAuth client): add the redirect URI
   `https://<project>.vercel.app/api/auth/google/callback`. Testing mode stays; test users as before.
7. **GitHub sign-in:** a GitHub OAuth app has one callback URL, so make a second app for production with callback
   `https://<project>.vercel.app/api/auth/github/callback`, and put its ID and secret on Render.
8. **Check:** open the Vercel address, sign in, ask a question, then ask for a long answer (to confirm it streams
   through Vercel's forwarding without being cut off). Also attach a file, try the mic, and send an invite.

### Without Vercel

The Render service serves the web app too (`src/kohda/cloud/web.py`; the Dockerfile builds it). Skip step 5. Set
`KOHDA_WEB_URL=https://<service>.onrender.com` and `KOHDA_PUBLIC_URL=https://<service>.onrender.com/api`, and use that
address in the redirect URIs of steps 6 and 7. Slack's addresses stay without `/api`.

Later, with a domain: `app.` on Vercel and `api.` on Render, set `KOHDA_COOKIE_DOMAIN` and `VITE_KOHDA_API_URL`, and
the `/api` forwarding is no longer needed.
