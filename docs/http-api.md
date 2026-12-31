# Kohda's HTTP API

Only Node calls these. Node mirrors them under `/api/v1/assistant/*` ([node-integration.md](node-integration.md)).
With `KOHDA_DOCS=true`, a Swagger UI is at `/docs` for the app's admins. The RAG routes are tagged `RAG ·` there, and the
page's introduction says which RAG work happens inside `/ask` and which is only in the `kohda-rag` command line.
Every answer carries `X-Request-Id`, the id on Kohda's log lines for that request.

## Headers on every request

| Header | Value |
|---|---|
| `X-Kohda-Key` | The shared `KOHDA_SERVICE_KEY`. Compared in constant time. Wrong or missing → 401. |
| `X-Kohda-User` | base64url JSON `{id, name, email, role, languages?}`: the person, as Node checked them. `id`, `email` and `role` are required. |
| `X-Kohda-Forward` | base64url JSON of the person's `cookie` / `authorization` / `x-spacematch-client` headers. Kohda sends these back to the app. |
| `X-Kohda-Channel` | `web` (default) · `slack_dm` · `slack_channel` · `coding`. Decides what knowledge and memory may be used. |

`languages` is a list of codes, main one first (`["ur", "en"]`). Unknown codes are dropped, and an empty list means English.

## Routes

| Route | Who | What |
|---|---|---|
| `GET /health` | anyone | `{ok: true}` (the Render health check) |
| `GET /theme` | person | The chat panel's colors from `THEME.md`, or `null` ([theme-installation.md](theme-installation.md)) |
| `GET /status` | person | `{enabled, name, dailyLimit, usedToday}` (`dailyLimit: 0` = no limit) |
| `GET /threads` | person | Their last 30 chats and every bookmarked one: `[{id, title, updatedAt, bookmarked, archived}]`. `?archived=true`: only the archived ones |
| `GET /threads/bookmarks` | person | The answers they bookmarked: `[{threadId, id, text, title}]` |
| `PATCH /threads/{id}` | owner | `{bookmarked?, archived?}` → the chat as in the list. Writing in an archived chat brings it back |
| `PUT /threads/{id}/messages/{messageId}/bookmark` | owner | `{on}`: bookmark an answer. An answer's `id` is its question's |
| `GET /threads/{id}/download` | owner | A ZIP: `chat.txt` and `files/` (200 MB of files at most; `chat.txt` names what isn't there) |
| `GET, PUT, DELETE /threads/{id}/share` | owner | Standalone only. The share link; PUT `{who: "workspace" \| "anyone"}` makes it or updates its copy |
| `GET /shared/{shareId}` | whoever has the link | Standalone only. The copy: words, sources and files Kohda made. `workspace` links need a sign-in |
| `GET /threads/{id}` | owner | The chat (shape below) |
| `DELETE /threads/{id}` | owner | Cancels pending actions, deletes checkpoints, images at Anthropic and the thread row |
| `POST /ask` | person | `{text (any length), threadId?, attachments?: [{id, name, mimeType, size?}] (max 10)}` → the chat |
| `POST /threads/{id}/confirm` | owner | Runs the waiting change(s) → the chat. Nothing waiting → 409. |
| `POST /threads/{id}/cancel` | owner | Nothing runs → the chat |
| `GET /admin/actions` | admin | Every proposed change and what happened (latest 300) |
| `GET /admin/usage?days=30` | admin | Questions, tokens, searches and estimated cost per person |
| `GET /admin/keys?days=30` | admin | Anthropic and Voyage keys (last 4 characters only) and spend |
| `GET` / `PUT /admin/settings` | admin | The `Rules` object ([configuration-and-deploy.md](configuration-and-deploy.md)) |

Memory, feedback and knowledge-admin routes come from RAG: [kohda-rag/admin-dashboard.md](kohda-rag/admin-dashboard.md).

## Streaming

Send `Accept: text/event-stream` to `/ask` or `/confirm` to get the answer as it's written. Each event is
`data: {json}\n\n`:

| Event | Meaning |
|---|---|
| `{type: "start"}` | Work has begun |
| `{type: "text", text}` | More of the answer. A later message in the same turn starts with a blank line. |
| `{type: "steps", steps: [...]}` | What has been done so far ("Checked Listings", "Searching the web…"). While the sandbox works, one line follows it: "Setting up a secure sandbox…", "Running Python in the sandbox…", "Writing report.xlsx…", "Checking the results…", "Saving the files to your chat…" (`graph/sandbox_progress.py`); when the reply is done it becomes "Ran code in the sandbox" |
| `{type: "done", thread}` | Finished: the same chat JSON as the non-streamed reply |
| `{type: "error", status, error}` | Failed |

A `: waiting` comment line is sent every 15 s to keep proxies from closing the connection. The work runs in its own
task: if the page closes, the answer (or the confirmed change) still finishes and is in the chat later. An error before
anything starts (a limit, an unknown chat) is a normal JSON error response, not a stream.

## The chat JSON

```json
{
  "id": "…", "title": "first question, up to 80 characters",
  "messages": [
    {"role": "user", "text": "…", "at": "ISO time", "files": [{"name", "mimeType", "id"}]},
    {"role": "assistant", "text": "Markdown answer", "at": "…",
     "steps": ["Checked Listings", "✓ Mark Maria's form as contacted"],
     "buttons": [{"label": "Open", "kind": "open", "value": "/listings"}],
     "sources": [{"title", "url"}], "sourcesSearched": true,
     "references": [{"n": 1, "title", "url"}],
     "images": [{"id": "up:…", "name", "mimeType"}],
     "files": [{"id": "up:…", "name", "mimeType"}],   // audio Kohda made (POST /assistant/audio) and sandbox files: a player / Download
     "coding": [{"kind": "plan", "session", "file", "title"}]}
  ],
  "pending": [{"id": "…", "label": "Inbox", "summary": "one sentence", "fields": [["Status", "Contacted"]]}]
}
```

- `steps` come from tool calls: reads ("Checked …"), finished changes (✓ / ✗ / "Not done: …"), web, knowledge, memory.
- `sources` are web pages the answer cites. With no citations, `sourcesSearched: true` lists the pages it searched instead.
- `references` are RAG sources cited as `[S1]`, only ones really found.
- `coding` lets the chat follow a Coding desk plan or build live (from `POST /coding/plans` or `/coding/tasks`).
- `pending` is the Confirm card. `fields` is the body in plain words, with generated ids left out.

## Errors

Always `{error: {code, message, details?}}`.

| Status | Code | When |
|---|---|---|
| 400 | `bad_request` | Empty or over-long question |
| 401 | `unauthorized` | Bad key or bad user header |
| 403 | `forbidden` | Admin or staff route for someone else |
| 404 | `not_found` | Not their chat |
| 409 | `thread_full`, `nothing_pending` | Per-chat limit reached; Confirm with nothing waiting |
| 429 | `daily_limit`, `chat_limit`, `rate_limited` | The person's limits; Anthropic busy |
| 502 | `assistant_failed` | Anthropic error (details carry its status and reason) |
| 503 | `assistant_off`, `assistant_key`, `assistant_credit` | No key, key rejected, out of credit |

## Editing a sent message

`POST /ask` with `threadId` and `editId` (the `id` of a sent message in that chat) replaces that message. It and everything after it leave the chat, and Kohda answers the new words. The message's files stay with it. A change waiting for Confirm is dropped. Changes already made stay made. It counts as one question.
