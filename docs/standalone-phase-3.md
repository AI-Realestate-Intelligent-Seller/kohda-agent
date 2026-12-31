# Standalone Kohda — Phase 3: project onboarding

A workspace adds one of its GitHub repositories as a **project**. Kohda downloads the repository once, at one branch, and reads it. It writes a **profile**: what the app is, its pages, its endpoints and its data. It also builds a **keyword index** of the code. An owner or admin checks the profile and approves it. From then on, a chat started in that project knows the app and can search and read its code.

The design is in `docs/superpowers/specs/2026-12-24-standalone-phase-3-onboarding-design.md`.

## How it works

1. **Add a project** (Projects › Add a project). Pick one of your GitHub repositories, or paste a link (`owner/name`, an https link, a `/tree/branch` link or a `git@` link). Then pick the branch. Kohda uses **your own GitHub connection** (Phase 2), so it only sees what you can see.
2. **The run.** It has six steps, and the page shows each one as it happens:
   - **Access:** checks the repository and branch, and pins the commit.
   - **Download:** fetches one tarball through GitHub (not `git clone`) and unpacks it safely into a temp folder. Kohda keeps regular text files only. It skips links, `..` paths, binaries, large files and secret files (`.env`, keys and similar). Secret-looking lines in the files it keeps are blanked.
   - **Map:** finds the languages, frameworks, entry points and docs. Plain code (no AI) finds the endpoints (Express, NestJS, Next.js, FastAPI, Flask, Django, Rails, Go, Laravel and OpenAPI), data models (Prisma, SQL, Drizzle, TypeORM, Mongoose, Django, SQLAlchemy and Rails) and pages (React and Vue routers, and file routes for Next, SvelteKit and Nuxt). These are marked **found**.
   - **Read:** Claude reads the most useful files in parts and takes notes. Anything only Claude saw is marked **inferred**. Repository text is always treated as data, never as instructions.
   - **Profile:** Claude writes the profile from its notes. Kohda then merges it with what the plain code found. It also picks up the app's colours with the theme scanner.
   - **Index:** splits the files into chunks and stores them for keyword search. The temp folder is then deleted.
3. **Review.** The profile opens for review. Owners and admins can change the summary, the domain, the prompt ideas and the skill files. They can also switch endpoints on or off. Reads and changes start on, and each change still needs Confirm in the chat. Deletes start off. Endpoints that look dangerous are blocked and can't be switched on. **Approve** makes the profile the one chats use. A re-run makes a new profile that also needs approving; your endpoint switches carry over to it.
4. **Chat.** "Chat about this project" opens a chat tied to the project. Kohda gets the approved profile and three tools: **search** the code (keyword search), **list** a folder and **read** a file. A thread stays tied to its project.

## Rules

- **Who:** everyone in the workspace sees the workspace's projects. Only owners and admins can add, re-run, cancel, edit, approve or delete.
- **Deleting a project with a chatbot.** The delete window offers **Remove the chatbot from my code first**, switched on. Kohda takes the chatbot out in a coding task and shows it on the project's page. **Approve** merges it and then deletes the project. Reject or Cancel keeps the project. Deploy your app afterwards, so the button disappears there. Without this step, the chatbot's code stays in your repository: its button still shows, but it stops answering. Code: `src/kohda/projects/removal.py`, migration `0030_remove_chatbot.sql`.
- **No budget.** Runs have no spending limit. The cost and tokens are counted and shown on the run, and **Cancel** stops a run at once.
- **Limits** (env, all optional): a repo of any size is read. `KOHDA_ONBOARD_ARCHIVE_MB`, `KOHDA_ONBOARD_MAX_ENTRIES` and `KOHDA_ONBOARD_UNPACKED_MB` can set a limit; 0 (the default) means none. Other limits: 1 MB per file (bigger files are skipped), 25 MB index per project, 100 MB index per workspace, 2 runs at once (the rest wait as queued), 8 read parts.
- **Keeping up to date:** press **Run again**. Kohda reads the branch's newest commit. There is no webhook yet.
- **Changing the branch:** an owner or admin presses the branch at the top of the project, or next to any repo in **Repos in this app**. Kohda reads the new branch. Until that is done, and if it fails, the project and its chatbot stay on the old branch. A project that was approved before is approved again by itself, so the chatbot uses the new details at once. Action switches are kept; words edited in the old details are not. If Kohda added the chat button and the new branch doesn't have it, the page offers to add it there.
- **Search** is keyword only: Postgres full-text plus fuzzy symbol matching. Words in code names are split, so `createTask` matches "create task". There are no embeddings yet.
- **Restarts.** Local Kohda and the one on Render share a database. While a run is going, its Kohda writes a heartbeat every 20 seconds. On startup, Kohda marks a run **interrupted** only if its heartbeat is over 2 minutes old. A run that has finished or was cancelled is never written over: a cancel from the other Kohda stops the run at its next step. Leftover temp folders are deleted on startup.

## Storage

Migration `0006_projects.sql` (`pg_trgm` in the `extensions` schema). RLS is on for every table.

| Table | What |
|---|---|
| `cloud.projects` | One per workspace, repository and branch |
| `cloud.project_runs` | Each run: status, steps, stats, cost, tokens, heartbeat |
| `cloud.project_profiles` | The profile from each run, the edits, and who approved it |
| `cloud.project_files` | The files kept, with their text |
| `cloud.project_chunks` | Chunks for search (`tsvector` plus a trigram index on symbols) |
| `cloud.project_threads` | Which chat thread belongs to which project |

## Setup steps

1. Apply the migration: `uv run kohda-cloud migrate` (the server won't start while it's pending).
2. Restart the server. No new keys: it uses the GitHub connection from Phase 2 and the Anthropic key Kohda already has.

## Code map

- **Backend:** `src/kohda/projects/`
  - `github_source.py`: pickers and the download.
  - `archive.py`: safe unpack.
  - `mapper.py` and `extractors/`: the plain-code map.
  - `profile.py`: Claude's reading, the profile and the merge.
  - `indexer.py`: chunks.
  - `runner.py`: runs, cancel and heartbeat.
  - `repository.py`: Postgres and memory.
  - `service.py`: JSON and the chat brief.
  - `tools.py`: the chat tools.
  - Routes in `cloud/routes/projects.py`.
  - Wired into `cloud/app.py`, `graph/builder.py`, `chat/service.py` and `chat/presenter.py`.
- **Web:**
  - `web/src/features/projects/`: list, onboard dialog, run progress and review.
  - The project chip and ideas in `features/chat/ChatPage.tsx`.
- **Tests:**
  - `tests/projects/`: reading, runner and API.
  - The Postgres test runs only with `KOHDA_CLOUD_TEST_DATABASE_URL`.
  - `web/src/features/projects/projects.test.tsx`.

## More repos in one project

An app's pages and its server are often in different repos, and people often onboard only the one they know.

- Under **Repos in this app**, Kohda suggests the likely other repo: "Is acme/shop-api your app's backend?" It looks at where the frontend's code says its API is (API clients, proxies, rewrites; `.env` files are never read) and matches that against the person's GitHub repos, their website field and their names.
- **Yes, add it** (or **Add another repo**) adds it and runs onboarding again over all of them. Each repo sits in its own folder, so the profile, search and endpoints cover the whole app.
- A project can have up to 3 more repos. Taking one out runs onboarding again too.

