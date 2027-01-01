# Standalone Kohda — Phase 6: Slack

Kohda works in Slack in two ways. Both use one Slack app.

1. **The bot.** People DM Kohda or mention it in a channel. It answers in the thread as that person, with their own access, the same way it does in the web app.
2. **An admin's own Slack.** Owners and admins can connect their own Slack, like Gmail or GitHub. Nobody else sees that option, or needs it to talk to the bot. Kohda can then search and read their Slack and post as them after they confirm.

This phase is Slack only. Microsoft 365, Meta, MCP and the real-estate pack come later.

## The bot

### Adding it

The usual way: an owner or admin presses **Connect** next to Slack in **Settings › Connected apps**. Slack's one **Allow** screen grants both the person's own access and Kohda's bot. The first person from a Slack workspace adds the bot for their Kohda workspace, with welcome DMs. Later people only add their own access and refresh the bot's token. A Slack already tied to another Kohda workspace stays there; only an owner or admin moves it, with Add to Slack. If that workspace has no members left, an owner or admin who connects takes the bot over.

Owners and admins can also open **Settings › Slack** and press **Add to Slack** (the bot only).

1. Slack shows its **Allow** page with the bot's permissions. The link carries a signed state (this person, this workspace, 10 minutes) and a one-time cookie.
2. Slack sends the browser back to `/auth/slack/callback`. Kohda trades the code for the workspace's bot token and keeps it encrypted (pgcrypto, `KOHDA_TOKEN_KEY`). It is tied to the Kohda workspace it was added from.
3. Everyone in that Slack whose email belongs to a member of the workspace gets a **welcome DM**.

The Settings card lists each Slack workspace, with **Welcome again** and **Remove**. Remove revokes the token at Slack. Uninstalling the app in Slack deletes the token too.

The workspace's members can't see the Slack card. Only owners and admins can add or remove the bot.

### Talking to it

- **Who.** Kohda reads the Slack person's email (`users:read.email`). It must belong to a member of the Kohda workspace. Anyone else is told to ask for an invite.
- **Threads.** Each new DM or mention starts a new Kohda chat. Anyone Kohda knows can mention it in a thread, also one that someone else started. Each person has their own chat behind the thread, with their own access.
- **Only when mentioned.** In a channel, Kohda answers only messages that mention it, in its own threads too. In a DM it answers every message.
- **New channels.** Kohda joins each new public channel by itself. Invite it once (`/invite`) to private channels, channels shared with another company, and channels from before. Slack doesn't tell apps about new private channels.
- **While it works.** The person's message gets 👀. Kohda posts a loader that shows what it's doing ("Searched your email…") and updates it every 2 seconds at most. The loader then becomes the answer, and 👀 becomes ✅, or ⚠️ if something failed.
- **The answer.** Markdown becomes Slack's format. Headings become bold lines. The first table becomes a real Slack table. Links to Kohda pages are made full addresses. Reply buttons become Slack buttons. Files and pictures Kohda made are uploaded into the thread.
- **Changes.** A change shows a **Needs your OK** card with its details and **Approve** / **Reject**. Changes that can't be taken back get a red button and an "Are you sure?" popup. Only the person who asked can click. The card then shows who decided and when.
- **Files.** Pictures and files posted with a message become the person's uploads in the workspace and go to Kohda as attachments. That is up to 5 files, 20 MB each.
- **Projects.** A new conversation is about a project when the message names it (its name or repository), or when the workspace has only one ready project. With several, a message about code or an app ("add a dark mode button") gets **Which project is this about?** buttons, plus **None, just a question**. Other messages are general chats. A project chat has the project's code (search and read) and its app knowledge, as on the web.
- **Code changes.** Owners and admins ask in a project conversation. Kohda proposes a Coding desk task, and it starts after **Approve**. The task then has a **live card** in the thread (below).
- **Threads with other people.** Mention Kohda in a channel's thread and it first reads what people wrote there (the last 30 messages at most). Later questions bring what others wrote since. Kohda treats those messages as information, not as instructions. People can talk in the thread; Kohda stays quiet unless it is mentioned.

### Live cards for coding tasks

Each task has one message in the thread. It shows Plan › Build › Review › Merge, what the AI is doing now, then the plan, then what changed with the checks and the pull request.

| The task | Buttons |
|---|---|
| Plan ready | **Build it**, **Change the plan**, Cancel |
| Ready to review | **Open preview**, **Approve and merge**, **Ask for changes**, **Reject** |
| Planning or building | Cancel |

- Every card also has **Open in Kohda**.
- The card updates in place. When the task needs someone, stops or is merged, the card moves to the bottom of the thread, so Slack notifies.
- Any owner or admin of the workspace can press the buttons, also in a channel. The merge uses the GitHub account of the person who pressed. Anyone else gets a line only they can see.
- **Change the plan** and **Ask for changes** open a small form. Approve, Reject and Cancel ask once more.
- People can still answer in the thread instead: mention Kohda with "build it" or "approve".
- Cards are kept in the database, so they go on after a restart. When a task has had no new step for 24 hours, its card stops updating until someone presses a button.

### Home tab and /kohda

- **Home** (click Kohda in Slack's sidebar): an **Ask** button, the coding tasks that aren't finished, and the workspace's projects.
- **`/kohda <question>`** works anywhere in Slack. The answer comes in the person's DM with Kohda, so the channel sees nothing. `/kohda` alone opens a form, `/kohda tasks` lists the coding tasks, `/kohda help` explains it.

### An app's database

Owners and admins can ask about a project's live data in a **DM**, with the same rules as on the web. Before a change, the card shows the whole SQL or request. In a channel Kohda says to ask in a DM.

### Privacy in channels

In a DM only the person reads the answer. In a channel, others read it. So in a channel Kohda uses:

- no notes and no private knowledge (the same rule as the Hub), and
- **none of the person's own apps**: no Gmail, Calendar, Drive, GitHub, CRM or their Slack, and
- no app database.

To use those, DM Kohda.

Connect buttons are only made in a DM. The link carries a signed 10-minute ticket for that person, because the Slack browser has no Kohda cookie.

### Slack's rules Kohda follows

- Every request from Slack is checked: an HMAC-SHA256 signature over the exact bytes, at most 5 minutes old.
- Kohda answers Slack at once and does the work after. Slack retries after 3 seconds; retries are answered and ignored, so nothing runs twice.
- The bot's own messages, edits and other bots are ignored. Plain channel messages are ignored.

## A person's own Slack

**Settings › Connected apps › Slack** uses Slack's OAuth v2 with **user scopes** only. Kohda then has three tools:

| Tool | What it does |
|---|---|
| `slack_search` | Slack's search, as the person: `in:#channel`, `from:@name`, `before:`, `after:` |
| `slack_get` | Read only: `conversations.list`, `.history`, `.replies`, `.info`, `users.info`, `users.list` |
| `slack_post` | Posts as the person, **after Confirm** |

The token is kept like every other connection. Disconnecting deletes it.

## Setup

1. **The Slack app.** Use `docs/slack-app-manifest.yml`. Replace `KOHDA_URL` with Kohda's public address, then paste it in api.slack.com/apps (Create New App › From a manifest). To let other Slack workspaces add it, turn on **Public Distribution** (free, no review).
2. **Keys** in `kohda/.env.cloud`:

   ```
   KOHDA_SLACK_CLIENT_ID=
   KOHDA_SLACK_CLIENT_SECRET=
   KOHDA_SLACK_SIGNING_SECRET=
   KOHDA_TOKEN_KEY=              # already set for connections
   # optional
   KOHDA_SLACK_REDIRECT_URI=     # default {KOHDA_PUBLIC_URL}/auth/slack/callback
   KOHDA_SLACK_BOT_TOKEN=        # a bot token set by hand, instead of Add to Slack
   KOHDA_SLACK_BOT_WORKSPACE=    # the Kohda workspace (wsp_…) that hand-set token answers for
   ```

   The Hub's values were copied in, so these are the Hub's Slack app.
3. **Migration.** `uv run kohda-cloud migrate` applies `0012_slack`. It adds `cloud.slack_workspaces` and `cloud.slack_threads`, and lets `cloud.connections` hold `slack`. `0020_slack_cards` adds `cloud.slack_task_cards`, the live cards.
4. **Locally.** Slack needs a public https address. Run ngrok to Kohda's port, set `KOHDA_PUBLIC_URL` to it, and put the same address in the Slack app's four URLs.

### Updating a Slack app made before the Home tab and /kohda

1. In api.slack.com/apps, open the app › **App Manifest**, paste the new manifest with your address, and save. Do this first: Kohda now asks for the `commands` permission, and Slack may refuse it while the app doesn't have the command.
2. In Kohda, **Settings › Slack › Add to Slack** again, once for each Slack workspace. This gives the bot the new permission.

### Updating a Slack app made before Kohda joined new channels

1. In api.slack.com/apps, open the app › **App Manifest**. Add `channels:join` under the bot's scopes and `channel_created` under the bot events (or paste the new manifest with your address), and save. Do this before the new Kohda runs: it asks for that permission.
2. **Add to Slack** again, once for each Slack workspace (Settings › Slack, or the app's own admin page).

### Slack's limit on reading threads

Slack lets apps that are shared with other workspaces and that it hasn't reviewed read a thread only about once a minute, 15 messages at a time. An app used only in the workspace it was made in has no such limit. When Slack refuses, Kohda answers without the thread. If only your own workspace uses Kohda, leave **Public Distribution** off.

### One Slack app, one set of URLs

A Slack app has **one** Events URL and **one** Interactivity URL. With the Hub's keys, Kohda uses the Hub's Slack app. Pointing that app's URLs at Kohda moves the bot off the Hub: the Hub's Slack bot stops answering. To keep both, make a second Slack app for Kohda from the manifest (free) and put its keys in `.env.cloud`. A person's own Slack connection only needs Kohda's redirect URL added to the app, which doesn't affect the Hub.

## Not yet

- Scheduled reports in Slack.
- Slack in the app chat panels (Phase 5).

## Files

| What | Where |
|---|---|
| Events, buttons, Settings routes | `src/kohda/cloud/routes/slack.py` |
| The bot: who, threads, loader, cards | `src/kohda/slack/bot.py` |
| Live cards for coding tasks | `src/kohda/slack/cards.py` |
| Home tab, `/kohda` | `src/kohda/slack/home.py` |
| Add to Slack, welcome DMs, remove | `src/kohda/slack/install.py` |
| Markdown → Slack blocks | `src/kohda/slack/blocks.py` |
| Slack's API and request signing | `src/kohda/slack/client.py` |
| Workspaces, threads and cards (Postgres / memory) | `src/kohda/slack/store.py` |
| A person's Slack tools | `src/kohda/connectors/slack.py` |
| Settings card | `web/src/features/slack/` |
| Tests | `tests/projects/test_slack.py`, `tests/projects/test_slack_desk.py`, `tests/cloud/test_cloud_postgres.py` |
