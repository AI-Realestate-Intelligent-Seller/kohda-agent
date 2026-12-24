# Standalone Kohda — Phase 6: Slack

Kohda works in Slack in two ways. Both use one Slack app.

1. **The bot.** People DM Kohda or mention it in a channel. It answers in the thread as that person, with their own access, the same way it does in the web app.
2. **A person's own Slack.** In Settings, each person can connect their Slack, like Gmail or GitHub. Kohda can then search and read their Slack and post as them after they confirm.

This phase is Slack only. Microsoft 365, Meta, MCP and the real-estate pack come later.

## The bot

### Adding it

The usual way: anyone presses **Connect** next to Slack in **Settings › Connected apps**. Slack's one **Allow** screen grants both the person's own access and Kohda's bot. The first person from a Slack workspace adds the bot for their Kohda workspace, with welcome DMs. Later people only add their own access and refresh the bot's token. A Slack already tied to another Kohda workspace stays there; only an owner or admin moves it, with Add to Slack.

Owners and admins can also open **Settings › Slack** and press **Add to Slack** (the bot only).

1. Slack shows its **Allow** page with the bot's permissions. The link carries a signed state (this person, this workspace, 10 minutes) and a one-time cookie.
2. Slack sends the browser back to `/auth/slack/callback`. Kohda trades the code for the workspace's bot token and keeps it encrypted (pgcrypto, `KOHDA_TOKEN_KEY`). It is tied to the Kohda workspace it was added from.
3. Everyone in that Slack whose email belongs to a member of the workspace gets a **welcome DM**.

The Settings card lists each Slack workspace, with **Welcome again** and **Remove**. Remove revokes the token at Slack. Uninstalling the app in Slack deletes the token too.

The workspace's members can't see the Slack card. Only owners and admins can add or remove the bot.

### Talking to it

- **Who.** Kohda reads the Slack person's email (`users:read.email`). It must belong to a member of the Kohda workspace. Anyone else is told to ask for an invite.
- **Threads.** Each new DM or mention starts a new Kohda chat. Replies in that thread go on with it. Only the person who started a thread can carry it on. Anyone else is told to start their own.
- **While it works.** The person's message gets 👀. Kohda posts a loader that shows what it's doing ("Searched your email…") and updates it every 2 seconds at most. The loader then becomes the answer, and 👀 becomes ✅, or ⚠️ if something failed.
- **The answer.** Markdown becomes Slack's format. Headings become bold lines. The first table becomes a real Slack table. Links to Kohda pages are made full addresses. Reply buttons become Slack buttons. Files and pictures Kohda made are uploaded into the thread.
- **Changes.** A change shows a **Needs your OK** card with its details and **Approve** / **Reject**. Changes that can't be taken back get a red button and an "Are you sure?" popup. Only the person who asked can click. The card then shows who decided and when.
- **Files.** Pictures and files posted with a message become the person's uploads in the workspace and go to Kohda as attachments. That is up to 5 files, 20 MB each.
- **Projects.** A new conversation is about a project when the message names it (its name or repository), or when the workspace has only one ready project. With several, a message about code or an app ("add a dark mode button") gets **Which project is this about?** buttons, plus **None, just a question**. Other messages are general chats. A project chat has the project's code (search and read) and its app knowledge, as on the web.
- **Code changes.** Owners and admins ask in a project conversation. Kohda proposes a Coding desk task, and it starts after **Approve**. Kohda then posts the task's news in the thread: plan ready, building, ready to preview, merged, or stopped. People answer in the thread ("build it", "approve", or what to change), and each step waits for Approve again. There is no separate code flow like the Hub's `feature:` / `bug:` prefixes.

### Privacy in channels

In a DM only the person reads the answer. In a channel, others read it. So in a channel Kohda uses:

- no notes and no private knowledge (the same rule as the Hub), and
- **none of the person's own apps**: no Gmail, Calendar, Drive, GitHub, CRM or their Slack. To use those, DM Kohda.

Connect buttons are only made in a DM. The link carries a signed 10-minute ticket for that person, because the Slack browser has no Kohda cookie.

### Slack's rules Kohda follows

- Every request from Slack is checked: an HMAC-SHA256 signature over the exact bytes, at most 5 minutes old.
- Kohda answers Slack at once and does the work after. Slack retries after 3 seconds; retries are answered and ignored, so nothing runs twice.
- The bot's own messages, edits and other bots are ignored. A plain channel message counts only as a reply in one of the bot's threads.

## A person's own Slack

**Settings › Connected apps › Slack** uses Slack's OAuth v2 with **user scopes** only. Kohda then has three tools:

| Tool | What it does |
|---|---|
| `slack_search` | Slack's search, as the person: `in:#channel`, `from:@name`, `before:`, `after:` |
| `slack_get` | Read only: `conversations.list`, `.history`, `.replies`, `.info`, `users.info`, `users.list` |
| `slack_post` | Posts as the person, **after Confirm** |

The token is kept like every other connection. Disconnecting deletes it.

## Setup

1. **The Slack app.** Use `docs/slack-app-manifest.yml`. Replace `KOHDA_URL` with Kohda's public address, then paste it in api.slack.com/apps (Create New App › From a manifest). Turn on **Public Distribution** (free, no review) so other workspaces can add it.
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
3. **Migration.** `uv run kohda-cloud migrate` applies `0012_slack`. It adds `cloud.slack_workspaces` and `cloud.slack_threads`, and lets `cloud.connections` hold `slack`.
4. **Locally.** Slack needs a public https address. Run ngrok to Kohda's port, set `KOHDA_PUBLIC_URL` to it, and put the same address in the Slack app's three URLs.

### One Slack app, one set of URLs

A Slack app has **one** Events URL and **one** Interactivity URL. With the Hub's keys, Kohda uses the Hub's Slack app. Pointing that app's URLs at Kohda moves the bot off the Hub: the Hub's Slack bot stops answering. To keep both, make a second Slack app for Kohda from the manifest (free) and put its keys in `.env.cloud`. A person's own Slack connection only needs Kohda's redirect URL added to the app, which doesn't affect the Hub.

## Not yet

- The Hub's auto-join of new public channels (`channel_created`).
- Slack's Home tab and slash commands.
- Slack in the app chat panels (Phase 5).

## Files

| What | Where |
|---|---|
| Events, buttons, Settings routes | `src/kohda/cloud/routes/slack.py` |
| The bot: who, threads, loader, cards | `src/kohda/slack/bot.py` |
| Add to Slack, welcome DMs, remove | `src/kohda/slack/install.py` |
| Markdown → Slack blocks | `src/kohda/slack/blocks.py` |
| Slack's API and request signing | `src/kohda/slack/client.py` |
| Workspaces and threads (Postgres / memory) | `src/kohda/slack/store.py` |
| A person's Slack tools | `src/kohda/connectors/slack.py` |
| Settings card | `web/src/features/slack/` |
| Tests | `tests/projects/test_slack.py`, `tests/cloud/test_cloud_postgres.py` |
