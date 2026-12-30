# Standalone Kohda: connecting an app without a repository

An app can describe itself to Kohda. Nothing is cloned or downloaded. The app's server sends its **app pack**: the same files as an agent folder (`AGENT.md`, `skills/*.md`, and `THEME.md` if it has one, see `agent-folder.md`).

## Connecting

1. The app's server makes a secret verifier and sends its admin to Kohda with the verifier's SHA-256 (the challenge).
2. An owner or admin of a Kohda workspace approves: `POST /workspaces/{id}/apps/connect`. Kohda sends them back to the app with a one-time code. The code goes only to the address they approved, and lasts 10 minutes.
3. The app's server swaps the code and the verifier for its panel id and signing secret: `POST /apps/token`.
4. The app's server sends its pack: `POST /apps/{panelId}/pack`, with the secret as a bearer token.

Your own app can skip steps 1 to 3. Whoever deploys sets `KOHDA_APP_CONNECT_KEY` on Kohda once, and the same key on the app. The app's admin then only presses Connect: the app's server calls `POST /apps/connect` with that key and gets its panel id and secret. Kohda makes a workspace for the app, owned by that admin's email. Connecting again sends the old panel id, so it goes back to the same project. Nobody opens Kohda.

The app's admins can manage everything from their own page. `GET` and `PUT /apps/{panelId}/actions` show what Kohda may do, switch actions on or off, and approve new files. `GET` and `PUT /apps/{panelId}/settings` hold the limits and tools for the app's chat. They can be stricter than the workspace's settings, never looser.

The chat opens only on addresses Kohda knows. Connecting adds the app's main address. `PUT /apps/{panelId}/addresses` with `{addresses}` adds the others, such as `http://localhost:5173` while testing. It never removes one. The Hub sends its own list by itself when someone opens the chat.

`GET /apps/{panelId}` tells the app how its project stands. `GET /apps/{panelId}/activity?days=30` gives its admin page what its people had Kohda change, and what they used. It covers only that app's people. Changes in a person's own connected apps, like Gmail, show that they happened but not what was in them. Connecting again keeps the project and makes a new secret. The old one stops working.

## Review

The pack becomes the project's profile, word for word. No AI rewrites it. An owner or admin approves it, as for a repository. Deletes start off. The skills can only be changed in the app.

The app sends a new pack when its files change:

- **Same access or less:** the new files are used at once.
- **More access:** the approved files stay in use until someone approves the new ones. This means new actions, a rule that is no longer blocked, an action that no longer asks to Confirm, or a skill or role open to more people.

## Rules

- A file with a line that looks like a password or key is refused.
- At most 100 skills and 1,500 actions. The patterns under `blocked` and `instant` must be simple.
- There are no code questions and no coding tasks for these projects.

## Setup

Apply migration `0022_app_projects.sql` (`uv run kohda-cloud migrate`). There are no new keys.

## In the app's chat

The chat on the app's pages works from the approved files:

- `AGENT.md` says who the assistant is there, its time zone, and which roles are staff. The rules every app gets are in `panel/app.md`.
- Kohda loads a skill first (`load_skill`). Then it can make the calls that skill lists (`app_call`), from the person's own page.
- Skills with `staff_only` show only to the roles under `roles: staff` and `roles: admin`.
- Changes ask to Confirm. The ones under `instant` don't.
- An action the owner switched off stays off, whatever a skill says. So does anything under `blocked`.
- Lookup results lose their secrets and long lists before Claude reads them.
- `about` isn't used here. Kohda looks those things up when it needs them.

## The Hub

The Hub's side is `backend/src/modules/kohda-connect`, and its files are in `backend/kohda-pack`. It sends them again by itself after they change.

## Files

`api: uploads:` in `AGENT.md` says where the app takes files. It must be a path of the app with these calls:

- `POST {uploads}` with name, size and mimeType gives an id and upload addresses. The browser sends the parts there.
- `POST {uploads}/{id}/complete` finishes it and gives the file's id, like `up:…`.
- `GET {uploads}/{id}/download` gives the file back.

Then the paperclip takes any file:

- Kohda keeps pictures and documents up to 20 MB, so it can read them. If a change needs one, the page puts it in the app first, and the app's id is sent.
- Videos, sound and bigger files go straight to the app.
- If a file can't be sent, the change isn't made.

Kohda never signs in to the app for this. The app's page moves the files, as the person.

## Reading aloud

`api: speak:` in `AGENT.md` is where the app turns text into speech: `POST {text}` gives audio. Then answers are read in the app's own voice, through the app's page. If it fails, Kohda's voice is used, then the browser's. The reason is in the browser's console.

## In Slack

An app's admins can add Kohda's bot to their Slack from the app's own admin page. The bot then answers that app's people, with their own access. They are never sent to Kohda.

- `api: server:` in `AGENT.md` says where the app's server answers Kohda. `POST {server}/people` says who may use Kohda. `POST {server}/session` gives a short sign-in for one answer. `POST {server}/end` ends it.
- Kohda signs each of these calls with the app's secret. The format is in `panel/remote.py`.
- In a shared channel, private skills, the person's own apps and their notes are off, because others read the answer. `slack: channels: full` in `AGENT.md` turns them on. The Hub does this. Connect links are never made in a channel.
- Lookups run at once. A change waits for Approve in Slack, and only the person who asked can press it.
- Files attached in Slack go into the app when a change needs them (up to 20 MB each).
- Apps connected with a pasted key (Follow Up Boss, Lofty, Lob) are connected in the app's own chat, not in Slack. Once connected, they work in Slack too.
- The app can also write in Slack itself, as this bot. `POST /apps/{id}/slack/{team}/call` makes one Slack call (messages, reactions, looking up a person). `POST /apps/{id}/slack/{team}/file` gives a file someone posted. Kohda keeps the Slack token.
- `slack: handoff: true` in `AGENT.md`: Kohda offers each new message to the app first, at `POST {server}/slack-event`. The app answers `{"taken": true}` when it does the work itself. If not, Kohda answers as usual. Replies in a Kohda conversation are never offered.
- Clicks on the app's own buttons (`coding_…`) go to `POST {server}/slack-action`. A button called `coding_ask_…` opens a popup first. Its value is `{"t": "…", "l": "title", "q": ["question"]}`. What the person writes goes to the app as `coding_answers`, with `{"t": "…", "said": "…"}`.
- The Hub uses this for the Coding desk's threads and the morning report.
- `GET /apps/{id}/slack`, `POST /apps/{id}/slack/start`, `POST /apps/{id}/slack/{team}/welcome` and `DELETE /apps/{id}/slack/{team}` manage it.
- One Slack workspace has one Kohda bot. Adding it for the app moves it there from the Kohda workspace it answered for.
- Slack must reach Kohda, and Kohda must reach the app. When both run on one computer, only Kohda needs a public address, such as ngrok.

- Each person can connect their own Slack too, from the app's settings page (`POST /apps/{id}/slack/person/status`, `/start`, `/disconnect`, with the person's `id`, `email`, `name` and `role`) or with Connect in the chat. They only allow their own access, never a bot. It must be a Slack workspace an admin added. Kohda refuses any other and revokes that token. From then on the bot knows them by that Slack account, even when their Slack email is not the one in the app.

- If the app has its own settings page for such a key, its server can hand it over: `POST /apps/{id}/keys/{app}/connect` with the person and `key` (and `second`, Lob's live key), and `/disconnect`. The Hub does this for Lob.

Needs migrations `0023_slack_app.sql` and `0024_slack_people.sql`.

## In the app's page

`web/public/kohda-panel.js` lists what a page can set: `navigate`, `changed`, `pick`, `offset` and `remove`.

## Not yet

- Coding tasks have no live progress card in this chat. A button opens the task's page.

Code: `projects/app_pack.py`, `cloud/routes/apps.py`. Slack: `panel/remote.py`, `slack/bot.py`. Tests: `tests/projects/test_app_pack.py`, `tests/projects/test_slack_app.py`.

## Welcoming someone new

`welcome:` in `AGENT.md` is what a new person sees when the app opens the chat for them.

```yaml
welcome:
  title: Welcome to the Hub
  text: Hi {name}, I'm Kohda.        # required; read aloud
  connect: [gmail, google_calendar]  # apps to offer; ones Kohda can't connect are left out
  tour: /home?tour=1                 # the app's own tour, optional
  topics:                            # a tap asks Kohda this, and the answer is read aloud
    - {label: CMA Builder, ask: "Explain the CMA Builder"}
```

- The app's page calls `KohdaPanel.open({ welcome: true, seen, failed })`. `seen` runs once the welcome is on the screen: remember it, so it shows only once. `failed` runs when there is no welcome or Kohda can't be reached: show the app's own tour.
- `KohdaPanel.welcomes` is true when the script can do this.
- The text is said, not shown. It is shown only when there is no voice at all.
- Text only: a changed welcome needs no new approval.
- Connect opens the company's sign-in window with a link from `POST /workspaces/{ws}/connections/{app}/link`. The link works for 10 minutes, for that person.
- A browser may block sound before the first click. Then the welcome stays quiet and "Hear it" plays it.
