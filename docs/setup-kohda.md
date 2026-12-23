# Installing Kohda in another app

Give this file to an AI coding agent working in another project, with a copy of the `kohda/` folder already placed in
that project. It says how to connect the existing Kohda code to a new app: the app's backend, its chat panel and a new
agent folder. It doesn't rebuild Kohda: for that, see [rebuild-spec.md](rebuild-spec.md).

**For the AI agent:** do the steps in order. At the start, fill in the checklist in Step 0 by reading the host
project, and stop to ask the developer about anything you can't settle from the code. Don't edit `kohda/src/`. Every
step here is done in the agent folder, in Kohda's settings, or in the host app.

## How the pieces fit

```
Browser (chat panel)
   │  same-origin calls with the person's normal sign-in: /api/…/assistant/*
   ▼
Host app backend  ── checks who the person is ──►  Kohda (Python, its own service)
   ▲                 adds 4 headers:                 │  reads the agent folder: what it knows and may call
   │                 service key, who they are,      │  asks Claude
   │                 their own sign-in headers       │
   └──────────── Kohda calls the app's API AS THAT PERSON, with their forwarded sign-in headers
```

- **The chat panel never talks to Kohda.** It only calls the host backend's `/assistant/*` routes, with the person's
  usual sign-in (cookie or token). The service key never reaches the browser.
- **The host backend is the only caller of Kohda.** It signs the person in, then passes the request on with four
  headers (Step 4).
- **Kohda works through the app's own API, as the person.** It has no database access to the app and no service
  account. The app's normal sign-in and role checks apply to every call, so Kohda can never do more than the person
  could do themselves.
- **Changes wait for Confirm.** Kohda proposes `POST`/`PUT`/`PATCH`/`DELETE` calls as a card. Nothing runs until the
  person taps Confirm in the panel.
- **The agent folder decides what Kohda knows and may call:** `AGENT.md` plus one Markdown skill file per area of the
  app. Changing the app Kohda works in means writing a new agent folder, with no code changes.

## Step 0: Check the host app

Fill this in from the host project before writing anything. Kohda needs every "Required" row.

| Question | Why | Required |
|---|---|---|
| Backend language and framework (Express, NestJS, Django, Rails, Laravel, …) | Step 4: copy the reference files, or build the same thing | Yes |
| How a request is signed in: a session cookie, `Authorization: Bearer …`, or both. Which header names? | These are forwarded to Kohda and back (`forward_headers`) | Yes |
| Will the API accept those same headers from a server-to-server call? Check for CSRF tokens, `Origin`/`Referer` checks, IP pinning, device binding | Kohda's calls come from its own server, not the browser | Yes |
| The API's base URL and path prefix (e.g. `https://app.example.com` + `/api/v1`) | `KOHDA_API_URL` and `api.prefix` | Yes |
| User roles (e.g. `admin`, `manager`, `member`) and which are staff or admin | `roles` in `AGENT.md`, `role` in the user header | Yes |
| A route that returns the signed-in user (`/me`, `/users/me`, …) | The `about` block and `X-Kohda-User` | Yes |
| The list of API routes (a routes file, OpenAPI spec, controllers) | Writing the skills (Step 3) | Yes |
| Frontend framework (React, Vue, Svelte, server-rendered, …) and where the signed-in layout lives | Step 5: where the panel mounts | Yes |
| File storage (S3, Supabase Storage, GCS, local disk) | The paperclip (optional, Step 4c) | No |
| A Postgres database Kohda can use (a separate schema is fine) | Saved chats survive restarts | Recommended |

**Stop and ask the developer if** the API only accepts calls made from the browser (strict CSRF with no header
alternative, or `Origin` checks that can't allow Kohda's server). Kohda can't work until the app accepts the
forwarded headers from its server. The usual fix is to accept the session cookie without a CSRF token when the
request also carries a header that only Kohda sends. That is a security decision for the developer.

## Step 1: Place the Kohda folder

Copy `kohda/` into the host project (for example `<repo>/kohda/`), **without** `.git/`, `.venv/`, `.env`,
`.pytest_cache/` and `.ruff_cache/`.

- Keep `agents/spacematch/`. Kohda's own tests load it, and it is the best worked example of a real agent folder.
- Your new agent folder goes beside it: `agents/<app-name>/` (Step 3).
- Don't change `src/kohda/`. If something in it seems wrong for the new app, ask the developer.

```bash
cd kohda
uv sync                # Python 3.12 + uv
uv run pytest -q       # must pass before you change anything: no keys or network needed
```

## Step 2: Kohda's settings

Copy `.env.example` to `.env` and set:

| Variable | Value for a new app |
|---|---|
| `KOHDA_SERVICE_KEY` | `openssl rand -hex 32`. The same value goes in the host backend. |
| `KOHDA_API_URL` | The host backend's origin **without** the API prefix, e.g. `http://localhost:3000` |
| `KOHDA_AGENT_DIR` | `agents/<app-name>` |
| `KOHDA_DATABASE_URL` | A Postgres URL (session pooler or direct, not a transaction pooler). Kohda creates its own `kohda` schema on startup. Empty = chats are kept in memory and lost on restart. |
| `KOHDA_ANTHROPIC_API_KEY` | The developer's Anthropic key. Without it, questions answer `503 assistant_off`. |
| `KOHDA_DAILY_LIMIT` | Questions per person per 24 hours. **Left unset, it is 60.** `0` = no limit. Ask the developer which they want. |
| `KOHDA_MAX_QUESTIONS` | Questions per chat before a new one is needed. **Left unset, it is 30.** `0` = no limit. With both at `0`, limits are off. |
| `KOHDA_SANDBOX` | `false`, unless the host app implements `POST /assistant/files` (Step 4c) |
| `KOHDA_GITHUB_TOKEN` | Leave empty (the admin code-reading tools stay off) |
| `KOHDA_DOCS` | `false` (its sign-in paths are set for the Hub) |
| `RAG_ENABLED` | Leave `false` (the default). Knowledge search has its own setup ([kohda-rag/](kohda-rag/architecture.md)). |

The other variables (model, web search) have working defaults. They are described in
[configuration-and-deploy.md](configuration-and-deploy.md).

The limits and web search settings come from `.env` only until an admin saves Kohda's settings
(`PUT /assistant/admin/settings`). After that, the saved row in `kohda.settings` wins, and changing `.env` does
nothing. To change them later, save the settings again (`"limitsOn": false` turns all limits off), or delete that row
so `.env` applies again.

## Step 3: Write the agent folder

This is the largest step. Read [agent-folder.md](agent-folder.md) first, then `agents/spacematch/AGENT.md` and two or
three of its skills (`skills/inbox.md` is a short one) as examples.

### 3a. AGENT.md

```markdown
---
name: Kohda                         # the assistant's name (keep, or the developer's choice)
app: the Portal                     # what users call the app, used in Kohda's own sentences
timezone: Europe/London
location: {city: London, region: England, country: GB}   # where web searches are focused
api:
  prefix: /api/v1                   # between KOHDA_API_URL and every skill path
  forward_headers: [cookie, authorization]   # exactly the headers the API signs people in with (Step 0)
roles:
  staff: [admin, manager]           # roles that may load skills marked staff_only
  admin: [admin]                    # roles that see the admin log, usage and settings
blocked:                            # never callable, whatever a skill lists (regex on the path, optional method first)
  - ^/auth(/|$)                     # sign-in, sign-up, password reset
  - ^/assistant(/|$)                # Kohda itself
  - ^/webhooks?(/|$)
  - ^/cron(/|$)
  - DELETE ^/users/[^/]+$           # deleting users: done by people, in the app
  - /callback$                      # OAuth callbacks
instant: []                         # harmless POSTs that may run without a Confirm card (e.g. making a share link)
about:                              # read as the person and given to Kohda with each chat
  - title: Profile
    path: /users/me
    fields: [name, email, role]
---
You are Kohda, the assistant inside <App>: <one paragraph about the business and who uses the app>.

# Answering
- Lead with the answer. Short, easy to scan.
- <the business's rules: money format, dates, what never to guess, who sees what>

# <App> pages
- <Page name> (/path): what it's for. (Kohda uses these for "open" buttons and to explain where things are.)
```

Rules:
- `role` values must be exactly what the host backend sends in `X-Kohda-User` (Step 4).
- **Block everything a chat must never do**: sign-in and passwords, payments started in the browser, OAuth
  connects, webhooks, admin impersonation, account deletion, and any route that returns secrets.
- `about` paths must be cheap reads the person may make. Drop the block if the app has no `/me` route.

### 3b. One skill per area of the app

Go through the app's routes and group them by area (customers, orders, invoices, …). For each area, write
`skills/<name>.md`:

```markdown
---
name: orders
title: Orders
description: One line saying when to load it (the model chooses skills from this line alone).
staff_only: false
endpoints:
  - GET /orders
  - GET /orders/{id}
  - PATCH /orders/{id}
---
What this area is and the words users use for it.

- GET /orders?status=open|closed&mine=true → list. Each: id, customer, total, status, createdAt.
- GET /orders/{id} → one order with its lines.
- PATCH /orders/{id} {"status": "shipped"|"cancelled", "note"?: up to 500} → the order. Who may: staff, or the owner.
```

- `endpoints` is the allow-list: Kohda can call only these paths, and only after loading the skill. `{name}` matches
  one path segment. Query strings are allowed on any listed path.
- Describe each endpoint's **inputs and outputs from the code**: field names, allowed values, limits, who may call
  it. Don't guess. Kohda's answers are only as good as these descriptions.
- Leave out endpoints that are dangerous, bulk, or browser-only. If a whole area is for staff, set `staff_only: true`.
- Keep each skill focused. A dozen small skills beat one big one.

### 3c. Check that it loads

```bash
cd kohda
uv run python -c "from pathlib import Path; from kohda.agent_folder import skills; a, s = skills.load_all(Path('agents/<app-name>')); print(a.name, a.app, len(s), 'skills')"
# prints e.g. "Kohda the Portal 9 skills"; a broken file raises an error that names it
```

## Step 4: The host backend

The backend adds one group of signed-in routes, `/assistant/*`, under its normal API prefix. Most of them pass
straight through to Kohda; the upload routes are the app's own.

### 4a. The four headers on every call to Kohda

| Header | Value |
|---|---|
| `X-Kohda-Key` | `KOHDA_SERVICE_KEY` |
| `X-Kohda-User` | base64url (no padding) of JSON `{"id", "name", "email", "role", "languages"?}` for the signed-in person. `id`, `email` and `role` are required. `role` must match `roles` in `AGENT.md`. `languages` is optional, e.g. `["es", "en"]` (main first). |
| `X-Kohda-Forward` | base64url of JSON `{header-name: value}`: the person's own sign-in headers from the incoming request, using exactly the names in `forward_headers` (lowercase). Only headers that are present. |
| `X-Kohda-Channel` | `web` |

Build `X-Kohda-User` from the session the backend has just checked, never from anything the browser sends.

### 4b. Routes that pass through to Kohda

The host route requires sign-in, then calls `KOHDA_URL + <Kohda path>` with the four headers and the same JSON body.

| Host route (signed in) | Kohda | Notes |
|---|---|---|
| `GET /assistant/status` | `GET /status` | Add `"files": true` when uploads exist (4c), so the panel shows the paperclip |
| `GET /assistant/theme` | `GET /theme` | On any error, answer `null` (the panel keeps its own look) |
| `GET /assistant/threads` | `GET /threads` | |
| `GET /assistant/threads/:id` | `GET /threads/{id}` | URL-encode the id |
| `DELETE /assistant/threads/:id` | `DELETE /threads/{id}` | |
| `POST /assistant/ask` | `POST /ask` | Streams (below). Body `{text, threadId?, attachments?}` |
| `POST /assistant/threads/:id/confirm` | `POST /threads/{id}/confirm` | Streams |
| `POST /assistant/threads/:id/cancel` | `POST /threads/{id}/cancel` | |
| `GET /assistant/admin/actions` | `GET /admin/actions` | Admins only (the app's own role check too) |
| `GET /assistant/admin/usage?days=30` | `GET /admin/usage?days=30` | Admins only |
| `GET` / `PUT /assistant/admin/settings` | `GET` / `PUT /admin/settings` | Admins only (limits, web search) |

Add `Cache-Control: private, no-store` to all of them.

**Streaming (`ask` and `confirm`).** When the browser's request has `Accept: text/event-stream`, call Kohda with the
same `Accept`. If Kohda answers `200` with `Content-Type: text/event-stream`, send the browser:
- `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: private, no-store, no-transform`, `X-Accel-Buffering: no`;
- the bytes exactly as they arrive, chunk by chunk, with no buffering and no compression.

Otherwise (an error before the answer started, or no `Accept`), pass Kohda's JSON and status code through. Events are
described in [http-api.md](http-api.md#streaming). If the browser disconnects, stop writing. Kohda finishes the answer
anyway, and the chat shows it when reopened.

**Timeouts:** about 170 s for plain JSON calls and 285 s for streams. The host's own server, proxy and hosting
platform must allow responses this long (check serverless function limits).

**Errors:**
- Kohda answers `{error: {code, message, details?}}`. Pass the status and body on.
- Exception: Kohda's `401` means the service keys don't match. Turn it into `502` with a message saying so, so the
  browser doesn't treat it as the person being signed out.
- A connection failure → `502 kohda_unreachable`. A timeout → `504`.

**Express reference.** If the host backend is Express on Node 18+, start from
[host-reference/kohda-proxy.express.ts](host-reference/kohda-proxy.express.ts). It has every route in the table,
the four headers, streaming and error handling, with no Hub code. Fill in its three TODOs (the forwarded header names,
reading the signed-in user, who is an admin), then mount it behind the app's sign-in middleware:
`app.use("/api/v1/assistant", express.json(), requireSignIn, kohdaRouter)`. For other stacks, build the same thing
from that file and this section: any HTTP client that can stream a response body works.

### 4c. Files (optional: the paperclip, images and documents)

Skip this if the app has no file storage: leave `files` out of `/assistant/status`, and the panel hides the paperclip.

Kohda never receives file bytes from the browser. The host stores the file, and the question carries only its id
`up:<id>`. Kohda then reads the file back as the person:

| Route (signed in) | Does |
|---|---|
| `POST /assistant/uploads {name, size, mimeType}` | Creates an upload owned by this person. Returns whatever the panel needs to send the bytes (a signed URL, or accept the bytes directly). |
| `POST /assistant/uploads/:id/complete` | Marks it ready. Returns `{id: "up:<id>", name, mimeType, size}`. |
| `GET /assistant/uploads/:id/content` | **Called by Kohda.** An image of this person's (any `image/*` except SVG), up to 30 MB. Body = the bytes, with `Content-Type` = its type. |
| `GET /assistant/uploads/:id/file` | **Called by Kohda.** A document of this person's (PDF, `.docx`, `.xlsx`, CSV, TSV, text, Markdown, JSON), up to 20 MB, as `application/octet-stream` with `X-File-Type: <its real type>`. |
| `GET /assistant/uploads/:id/download` | The panel's Download link and players: any upload of theirs, `Content-Disposition: attachment`. |
| `POST /assistant/files {name, mimeType, data (base64)}` | Only with `KOHDA_SANDBOX=true`: saves a file Kohda's code sandbox made, as a new upload of the person's (max 8 MB). Returns `{id: "up:…", name, mimeType}`. |

**Ownership is the security check.** Store uploads under the user's id (e.g. `chat-uploads/<userId>/<id>/`) and serve
only the signed-in person's own. Kohda calls these routes with the person's own headers, so the same check protects
it. On every file response, send `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`.
Ids are `[A-Za-z0-9_-]{10,40}`. The `up:` prefix is added in the JSON and stripped in URLs.

The Hub's version (S3-style signed part uploads, 16 MB parts, up to 5 GB) is in
`backend/src/modules/assistant/assistant.uploads.ts` and `assistant.routes.ts` in the Hub repository (not in `kohda/`). A simpler single-request upload is
fine for a new app.

## Step 5: The chat panel (frontend)

The panel is a normal frontend component in the host app, shown only to signed-in people. It calls **only** the host
backend's `/assistant/*` routes, with the person's normal sign-in. It never calls Kohda, and never sees the service key.

### 5a. Where it goes

- Mount it once, in the layout that wraps signed-in pages (next to the header or main outlet), so it stays open while
  the person moves between pages.
- A floating button (bottom-right) opens a side panel, or a full-screen sheet on phones.
- On load, call `GET /assistant/status`. If it fails, or `enabled` is false, show nothing.

### 5b. The API it uses

```ts
// assistantApi.ts: framework-free. `base` is the app's API prefix, e.g. "/api/v1". credentials "include" sends the
// session cookie; add the app's Authorization header instead if it uses tokens.
type Pending = { id: string; label: string; summary: string; fields: [string, string][] };
type Button = { label: string; kind: "reply" | "open" | "copy" | "text" | "email"; value: string; subject?: string };
type Message =
  | { role: "user"; text: string; at: string; files?: { id?: string; name: string; mimeType: string }[] }
  | { role: "assistant"; text: string; at: string; steps: string[]; buttons?: Button[];
      sources?: { title: string; url: string }[]; sourcesSearched?: boolean;
      images?: { id: string; name: string; mimeType: string }[]; files?: { id: string; name: string; mimeType: string }[] };
export type Thread = { id: string; title: string; messages: Message[]; pending: Pending[] };
export type Live = { text: string; steps: string[] };

const base = "/api/v1";
async function json<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(base + path, { credentials: "include", ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) } });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw Object.assign(new Error(body?.error?.message ?? "Something went wrong."), { status: res.status, code: body?.error?.code });
  return body as T;
}

/** ask and confirm: the answer arrives as it is written (onLive), then the finished thread. */
async function streamed(path: string, body: unknown, onLive: (l: Live) => void): Promise<Thread> {
  const res = await fetch(base + path, { method: "POST", credentials: "include",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream, application/json" },
    body: body === undefined ? undefined : JSON.stringify(body) });
  if (!res.headers.get("content-type")?.includes("text/event-stream")) {
    const data = await res.json().catch(() => null);
    if (!res.ok) throw Object.assign(new Error(data?.error?.message ?? "Something went wrong."), { status: res.status, code: data?.error?.code });
    return data as Thread;
  }
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  const live: Live = { text: "", steps: [] };
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop()!;
    for (const raw of events) {
      if (!raw.startsWith("data: ")) continue;            // ": waiting" lines keep the connection open
      const e = JSON.parse(raw.slice(6));
      if (e.type === "done") return e.thread as Thread;
      if (e.type === "error") throw Object.assign(new Error(e.error?.message ?? "Something went wrong."), { status: e.status, code: e.error?.code });
      if (e.type === "text") live.text += e.text;
      if (e.type === "steps") live.steps = e.steps;
      onLive({ ...live });
    }
  }
  throw new Error("The answer was cut off. Reopen the chat in a minute to see it.");
}

export const assistantApi = {
  status: () => json<{ enabled: boolean; name: string; dailyLimit: number; usedToday: number; files?: boolean }>("/assistant/status"),
  theme: () => json<Record<string, string> | null>("/assistant/theme"),
  threads: () => json<{ id: string; title: string; updatedAt: string }[]>("/assistant/threads"),
  thread: (id: string) => json<Thread>(`/assistant/threads/${encodeURIComponent(id)}`),
  ask: (text: string, threadId: string | undefined, attachments: unknown[], onLive: (l: Live) => void) =>
    streamed("/assistant/ask", { text, ...(threadId ? { threadId } : {}), ...(attachments.length ? { attachments } : {}) }, onLive),
  confirm: (threadId: string, onLive: (l: Live) => void) => streamed(`/assistant/threads/${encodeURIComponent(threadId)}/confirm`, undefined, onLive),
  cancel: (threadId: string) => json<Thread>(`/assistant/threads/${encodeURIComponent(threadId)}/cancel`, { method: "POST" }),
  remove: (threadId: string) => json<{ deleted: boolean }>(`/assistant/threads/${encodeURIComponent(threadId)}`, { method: "DELETE" }),
};
```

### 5c. What the panel must do

| Part | Behavior |
|---|---|
| Input | A text box (max 4,000 characters) and Send. Enter sends, Shift+Enter adds a line. Disabled while an answer is being written. |
| Asking | `ask(text, threadId, attachments, onLive)`. Show the question at once. While waiting, show `live.steps` (e.g. "Checked Orders") and `live.text` as it grows. When it returns, replace everything with the returned thread, and keep `thread.id` for the next question. |
| Messages | `text` is Markdown: render it (bold, lists, headings, tables, links). Never render it as raw HTML. Show `steps` small and grey above an answer. |
| Confirm card | When `thread.pending` isn't empty, show one card per item: `label` as the title, `summary`, then `fields` as label/value rows. **Confirm** calls `confirm(thread.id, onLive)` (streamed like ask). **Cancel** calls `cancel(thread.id)`. Disable both while either runs. While a card is waiting, a new question cancels it (Kohda marks it expired), so say so near the input. |
| Buttons | Under the latest answer only. `reply`: send `value` as the next question. `open`: a value starting with `/` is an app route (use the router); `https://…` opens in a new tab. `copy`: copy `value` to the clipboard. `text`: `sms:?&body=<value>`. `email`: `mailto:?subject=<subject>&body=<value>`. |
| Sources | When `sources` is set, list them as links under the answer ("Sources", or "Searched" when `sourcesSearched` is true). |
| Images and files | `images` and `files` hold upload ids (`up:…`). Fetch `/assistant/uploads/<id without up:>/content` (images) or `/download` (files) **with credentials**, then show them through `URL.createObjectURL`. A plain `<img src>` would skip a token-based sign-in. Only when Step 4c exists. |
| Paperclip | Only when `status.files` is true: upload each file (Step 4c), then send `[{id, name, mimeType, size}]` (max 10) as `attachments`. |
| Chat list | `threads()` for a "Past chats" list. Opening one calls `thread(id)`. A "New chat" button clears the current thread. Delete calls `remove(id)`. |
| Errors | Show `error.message` in the panel. `429` = the person's limit (show the message as it is), `502`/`504` = try again, `503` = the assistant isn't set up. |
| After Confirm | The app's data changed: refresh the current page's data (or reload it) so the person sees the change. |
| Limits | `status.dailyLimit` (0 = none) and `usedToday`: optional "12 of 60 today" text. |

### 5d. Copying the Hub's panel (React only)

The Hub's panel is `frontend/src/components/assistant/AssistantPanel.tsx` (about 1,260 lines) with
`assistant-panel.css`, `KohdaAvatar.tsx`, `KohdaFace.tsx`, `lib/assistantApi.ts` and `lib/kohdaTheme.ts`. These files are in the Hub repository, not in `kohda/`: ask the developer for them. The panel is tied
to the Hub, so for a new app **building a smaller panel from 5b and 5c is usually faster**. If the developer wants the
Hub's look, copy those files and remove:
- the mic and read-aloud (`useRealtimeTranscription`, `viktor-speech`, `speak`, `listen`);
- Google Drive (`driveApi`, `pickFromMyDrive`, `DriveCards`);
- listings and the tour (`listingsApi`, `useListingsData`, `/home?tour=1`);
- the Coding desk (`CodingWatch.tsx`, the `coding` field);
- "View as" (`isViewingAs`);
- the Hub's `useApiData`, `ApiError`, `useCurrentUser`, `sonner`, and its upload helper (`uploadInParts` from
  `reelStudioApi`). Replace these with the host app's equivalents, or with the client in 5b.

### 5e. Colors

To match the host app's colors, follow [theme-installation.md](theme-installation.md) (`kohda-theme scan` writes
`THEME.md`, and `GET /assistant/theme` returns it). A panel built from scratch can skip this and use the app's own CSS
variables directly.

## Step 6: Hub-only features (leave off)

Kohda's code supports these, but they depend on Hub routes or services a new app won't have. They stay off when
nothing points at them:

| Feature | Off by |
|---|---|
| Code sandbox files | `KOHDA_SANDBOX=false`, unless `POST /assistant/files` exists |
| Reading code on GitHub (admins) | Empty `KOHDA_GITHUB_TOKEN` |
| Knowledge search and memory (RAG) | `RAG_ENABLED=false` (the default). Its keyword lists and paths are about the Hub (`rag/config.py`, `rag/retrieval.py`). Setting it up for a new app is a separate job. |
| Swagger UI | `KOHDA_DOCS=false`. Its sign-in paths are the Hub's (`docs_sign_in_path` …). |
| Slack, Coding desk, admin database tool, Google connect links, images, audio | No skill in the new agent folder lists their routes, so Kohda never calls them |
| Hub record types in the feedback API (`cma_report`, `listing`, …) | Only used by RAG feedback, which stays off |

## Step 7: Run and prove it works

1. Start the host app, then Kohda (`cd kohda && uv run kohda`, port 8000). Set `KOHDA_URL=http://localhost:8000` and
   `KOHDA_SERVICE_KEY` in the host backend, and restart it.
2. `curl localhost:8000/health` → `{"ok": true}`.
3. Sign in as a normal user and open the panel. It appears, and `/assistant/status` answers 200.

Then test each of these in the panel, and fix the agent folder or backend until all pass:

| Test | Expected |
|---|---|
| A question about the person's own data ("my open orders") | A "Checked …" step, then a correct answer from the app's data |
| A change ("mark order 1042 as shipped") | A Confirm card that names the order and the new value. Nothing changes until Confirm. Confirm makes the change once, and the app's page shows it. |
| Cancel on a card | Nothing changes |
| Something they can't do (another user's record, an admin route as a normal user) | The app refuses (403/404), and Kohda says so plainly |
| A staff-only area as a normal user | Kohda can't load that skill |
| Another user opens your chat id (`GET /assistant/threads/<id>`) | 404 |
| Close the tab mid-answer, then reopen the chat | The answer is there |
| A file attached (if 4c exists) | Kohda describes the image or document |
| Wrong `KOHDA_SERVICE_KEY` on the host | A clear "keys don't match" error, not a sign-out |

Kohda's own tests must still pass: `cd kohda && uv run pytest -q`.

## Step 8: Deploy

- Kohda: the `Dockerfile` and `render.yaml` in `kohda/` deploy it to Render as a web service with health check
  `/health`. Any Docker host works. Set the `KOHDA_*` variables there, with `KOHDA_API_URL` = the host backend's
  public URL.
- The host backend: set `KOHDA_URL` (Kohda's URL) and `KOHDA_SERVICE_KEY` in production.
- Kohda must reach the host API over the network, and the host must reach Kohda.
- The agent folder is built into the image: after editing it, redeploy Kohda.

## Troubleshooting

| Symptom | Check |
|---|---|
| Every question fails with "keys don't match" | `KOHDA_SERVICE_KEY` differs between the host and Kohda |
| Kohda answers, but every lookup fails with 401/403 | `forward_headers` doesn't match the app's sign-in headers; the app rejects server calls (CSRF, `Origin`); or `api.prefix` / `KOHDA_API_URL` is wrong |
| "I can't do that here" for a normal request | The endpoint isn't in any skill, is `blocked`, or the skill is `staff_only` and the role isn't in `roles.staff` |
| Answers appear only at the end, all at once | A proxy is buffering the stream: send `X-Accel-Buffering: no` and turn compression off on the stream route |
| Kohda won't start | A broken `AGENT.md` or skill file; the log names it |
| Chats vanish after a restart | `KOHDA_DATABASE_URL` is empty |
| A daily or per-chat limit stops people | `KOHDA_DAILY_LIMIT` / `KOHDA_MAX_QUESTIONS` are unset (defaults 60 and 30) or not `0`; or an admin saved settings with limits on, which beat `.env` (Step 2) |
| `503 assistant_off` / `assistant_key` / `assistant_credit` | No Anthropic key, key rejected, or out of credit |
