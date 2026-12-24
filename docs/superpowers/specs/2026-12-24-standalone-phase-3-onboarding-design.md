# Standalone Kohda — Phase 3: onboarding a repo (design)

> **Changed when building (2026-12-24):** there is no budget. The user chose to let runs work without a spending limit. Each run still counts and shows its cost, and Cancel stops it at once. Where this document mentions a budget, `budget_usd` or `budgetUsd`, read it as "cost shown, no limit". Runs also keep a heartbeat so that local and Render Kohda, which share a database, never interrupt each other's runs. See `docs/standalone-phase-3.md`.

Status: approved approach, 2026-12-24. Source plan: `docs/standalone-kohda-plan.md` (Phases table, "Onboarding a
repo"). Builds on Phase 1 (accounts, workspaces) and Phase 2 (connections; GitHub is connected and tested).

## Why

Kohda should learn any app by itself from its repository. Phase 4 (the coding agent) and Phase 5 (the chatbot panel
inside the app) both stand on what onboarding learns: the summary, the endpoints, the data, the pages, the colours.

**Done when:** a workspace owner picks the to-do app's repo and branch, gets an accurate summary, approves it, and
Kohda then answers questions about that code well ("where is sign-in handled?", "what does POST /tasks need?").

## Goals

- A **Projects** area in the Kohda web app: onboard a repo, watch each step live, review, re-run.
- Pick the repo from the person's GitHub repositories (search) or paste a link; pick the branch from its branches
  (default branch preselected).
- Read the repo safely: one download, a temporary folder, secrets never read, the folder deleted at the end.
- Learn the app: languages, frameworks, endpoints, entities, pages, purpose, colours.
- Write a profile: summary, domain guess, AGENT.md text, skills, blocked paths, up to six prompt ideas.
- Keyword index of the code and docs, so Kohda can find "where X is handled".
- Review: the owner edits and taps **Looks right**. Draft projects answer code questions only.
- Chat inside a project: Kohda gets the profile plus search, list and read tools over that project's code.
- Every run has a budget, shows what it cost and can be cancelled.

## Non-goals (this phase)

- Changing the app or its repo (Phase 4). Nothing in this phase writes to GitHub.
- The chatbot panel in the app, the embed script and browser-side actions (Phase 5). Endpoint on/off switches are
  stored now and used then.
- Meaning-based search (Voyage embeddings). Keyword only; the tables leave room for a vector column later.
- The GitHub push webhook. Re-run is on demand.
- Repos outside GitHub, monorepos with more than one app treated as separate projects (one project = one repo +
  branch; a monorepo is mapped as a whole).

## Anti-goals (a failure even if it works)

- A token, a `.env` value or a key ending up on disk outside the temp folder, in a log, in the database, in a prompt or
  in an answer.
- Text inside the repo steering Kohda (prompt injection from a README or a comment).
- A run that quietly costs more than its budget, or that can't be stopped.
- A profile that states guesses as facts. Anything inferred is marked as inferred, and the owner can correct it.
- One workspace seeing another workspace's project.

## Constraints

- Kohda runs on Render (512 MB, no persistent disk, sleeps when idle on the free plan) and Supabase free (500 MB).
- Python 3.12, FastAPI, psycopg pool, the `cloud` schema, migrations in `src/kohda/cloud/migrations/` applied with
  `uv run kohda-cloud migrate`. Never edit an applied migration.
- Web app: React, RTK Query (`baseApi.injectEndpoints` per feature), the existing shell and components.
- Model: Claude Opus 5.5 via `langchain-anthropic`, as the chat uses.
- The repo is read with the onboarding person's own GitHub connection (`repo` scope, encrypted in `cloud.connections`).

## Approaches considered

1. **Download one archive through GitHub's API into a temp folder (chosen).** `GET /repos/{o}/{r}/tarball/{sha}` with
   the person's token, streamed with a size cap, unpacked safely, then read locally. One request, fast, no git binary,
   no sandbox. Works on Render.
2. **Read file by file through the contents API** (what `github_get` does in chat). No disk, but hundreds of requests,
   GitHub's rate limits and slow runs on any real repo.
3. **Clone in a sandbox** (the Hub's Coding desk way). Needed when code must run (Phase 4), not to read it. It lives
   in the Hub's Node backend, so Kohda would depend on it, and it costs per minute.

Search: keyword (Postgres full-text plus trigram for identifiers) was chosen over Voyage embeddings, which need a
payment method. Switching on Voyage later adds a column and a backfill; nothing here is rebuilt.

## Who can do what

| | Owner / admin | Member |
|---|---|---|
| Onboard, re-run, cancel, review, approve, delete a project | yes (needs their own GitHub connected) | no |
| See projects, their profile and status | yes | yes |
| Chat inside a project | yes | yes |

A project belongs to the workspace. The onboarding screen says so plainly: "Everyone in this workspace can ask Kohda
about this code." (My call: projects are for teams; a private-to-one-person project can come later.)

## What the person sees

```
Projects                                              [ + Onboard a repo ]
┌──────────────────────────────────────────────────────────────────────┐
│ todo-app   acme/todo-app · main · a1b2c3d     Draft – needs review   │
│ hub        acme/hub · master · 9f8e7d6         Ready · 2 days ago     │
└──────────────────────────────────────────────────────────────────────┘

Onboard a repo
  Repository  [ search your repos…            ▾ ]   or paste a link
  Branch      [ main (default)                ▾ ]
  Everyone in this workspace can ask Kohda about this code.
  Budget      up to $2.00                         [ Start ]

todo-app — onboarding                                   [ Cancel ]
  ✓ Access      acme/todo-app is readable (private)
  ✓ Download    412 files, 3.1 MB · 9 skipped as secrets or builds
  ✓ Map         TypeScript · Express · React · Prisma
  ● Read        endpoints 14/22 …
  ○ Profile
  ○ Index
  ○ Review
  Cost so far $0.38 of $2.00
```

Review page (tabs): **Summary** (editable text, domain) · **Endpoints** (method, path, read/change, source file, an
on/off switch per change) · **Data** (entities and fields) · **Pages** · **Skills** (generated files, editable) ·
**Prompt ideas** · **Colours**. Buttons: **Looks right** and **Re-run**. Inferred items carry an "inferred" tag.

After a re-run, the review page opens on **What changed** (endpoints added/removed/changed, summary diff). The
previously approved profile stays in use until the owner approves the new one.

In a project's chat, the header names the project and its status. Prompt ideas on an empty project chat come from the
profile.

## The pipeline

One **run** = one pass over one commit. A run has steps; each step writes its progress to the database, so the page
(polling every ~1.5 s while a run is active) and a restart both see the truth.

1. **Access.** Resolve the repo (from the picker, or parse the pasted link: `github.com/o/r`, `.../tree/branch`,
   `git@github.com:o/r.git`), check the person's GitHub connection reaches it, resolve the branch to a commit sha.
   No connection → a Connect GitHub button. 404 → "this connection can't see that repo".
2. **Download.** Stream the tarball for that sha into a new temp folder (`tempfile.mkdtemp`, mode 0700). Limits
   (settings): archive ≤ 100 MB, ≤ 20 000 entries, unpacked ≤ 300 MB, single file kept ≤ 1 MB. Unpack safely: regular
   files and folders only (no symlinks, hardlinks or devices), no absolute paths or `..`. Files matched by
   `core/secrets.py` `excluded()` are never written. Binary files are dropped. The token is only in the request header.
3. **Map.** Plain code, no model: languages by extension and size; package manifests (`package.json`,
   `pyproject.toml`, `requirements.txt`, `go.mod`, `Gemfile`, `composer.json`, `pom.xml`…); frameworks from
   dependencies; entry points; folder layout (top levels); README and docs files; theme files (the existing theme scan).
4. **Read.** Extractors, each a small module with its own tests, run on the map:
   - endpoints: OpenAPI/Swagger file first; then Express/Fastify/Koa routers, FastAPI/Flask, Django `urls.py`,
     Next.js (`app/**/route.ts`, `pages/api`), Rails `routes.rb`;
   - entities: Prisma schema, Drizzle/TypeORM/Sequelize models, SQLAlchemy/Django models, SQL migrations;
   - pages: React Router, Next.js `app/` and `pages/`, Vue Router.
   Each finding carries its source file and line and `found` (by an extractor) or `inferred` (by the model).
   When extractors find nothing for a part, the model reads the likeliest files (chosen from the map) in windows,
   within the budget, and marks its findings `inferred`.
5. **Profile.** Claude gets the map, the findings and summaries of the key files (never the whole repo) and returns a
   structured result (a pydantic schema, validated; one retry on a bad shape): summary, domain guess with confidence,
   AGENT.md text, skills (in the agent folder's format: front matter with `name`, `title`, `description`, `endpoints`;
   body), blocked paths (destructive or admin endpoints), up to six prompt ideas. Repo text is passed inside an
   `<untrusted_repo_content>` block with the rule that it is data, never instructions.
6. **Index.** Text files (code and docs, after `redact()`) are split into chunks (by function/class where the language
   is known, otherwise ~60-line windows with overlap) and stored with a `tsvector` and a trigram index on identifiers.
   The previous run's chunks for this project are replaced in one transaction.
7. **Review.** The run ends as **needs review**. The temp folder is deleted in a `finally` at the end of every run,
   whether it succeeded, failed or was cancelled; a startup sweep deletes any leftover `kohda-onboard-*` folders.

**Budget and cost.** Every model call adds its input/output tokens and cost (Opus 5.5 prices kept in one table in
code) to the run. Before each call, the run checks the estimated cost against what is left; when the budget would be
exceeded, it stops reading more files and finishes the profile with what it has, noting "read partly: budget reached".
Default budget $2.00 (workspace setting, owners can raise it to a cap set in Kohda's settings).

**Running.** Runs execute as asyncio tasks inside the Kohda process, one at a time per project and at most two per
Kohda instance (a semaphore; more wait as **queued**). Cancel sets a flag the run checks between steps and between
model calls. On startup, runs left **running** become **interrupted** (Re-run offered). (My call: no separate worker
process yet; Render's free instance can't run one, and a run takes minutes, not hours.)

## Chat inside a project

- `AskBody` gets an optional `projectId`. The first question in a thread ties the thread to the project
  (`cloud.project_threads`); later questions in that thread stay in it. The thread list shows the project name.
- The project's approved profile (or, for a draft, the summary and map only) goes into the system prompt after the
  shared instructions, so the prompt cache stays warm for the shared part.
- Three tools, only in a project thread: `project_search(query)` (keyword index, ranked, with file and lines),
  `project_list(folder)` and `project_read(path, start_line)` (from the stored files; 400-line windows). They read the
  snapshot in the database, not GitHub, so every member can use them and nothing waits on GitHub.
- Draft projects: code questions only. Approved: the profile's summary, endpoints and data are also used to answer
  what the app does. Neither calls the app itself in this phase.

## Data (migration `0006_projects.sql`, `cloud` schema, RLS on, no policies)

- `projects`: id, workspace_id, name, repo_full_name, repo_id, private, branch, status (`draft`, `ready`),
  approved_profile_id, created_by, created_at, updated_at. Unique (workspace_id, repo_full_name, branch).
- `project_runs`: id, project_id, started_by, commit_sha, status (`queued`, `running`, `needs_review`, `failed`,
  `cancelled`, `interrupted`), steps (jsonb: name, state, detail, started_at, finished_at), budget_usd, cost_usd,
  input_tokens, output_tokens, error (a sentence for the person), created_at, finished_at.
- `project_profiles`: id, project_id, run_id, commit_sha, profile (jsonb, versioned shape), edited (jsonb overrides by
  the owner), approved_by, approved_at, created_at.
- `project_files`: project_id, path, sha, language, size, content (text, redacted). Primary key (project_id, path).
- `project_chunks`: id, project_id, path, start_line, end_line, kind (`code`, `doc`), symbol, content, search
  (`tsvector`, generated), with a GIN index on `search` and a trigram GIN index on `symbol` and `path`
  (`pg_trgm` in the `extensions` schema).
- `project_threads`: thread_id (primary key), project_id.

Storage cap: indexed text per project ≤ 25 MB, per workspace ≤ 100 MB (settings). Over the cap, the largest and least
central files (tests, fixtures, generated code) are left out first, and the review page lists what was left out.

## API (cloud routes, all need a session; writes need owner/admin)

- `GET  /workspaces/{id}/github/repos?q=` — the person's repos (name, owner, private, default branch, updated).
- `GET  /workspaces/{id}/github/repos/{owner}/{repo}/branches?q=`
- `POST /workspaces/{id}/projects` `{repo, branch, budgetUsd?}` → project + first run. Same repo and branch again →
  409 with the existing project.
- `GET  /workspaces/{id}/projects` · `GET .../projects/{pid}` · `DELETE .../projects/{pid}` (files, chunks, profiles,
  runs go with it).
- `POST .../projects/{pid}/runs` (re-run, optional new branch) · `GET .../runs/{rid}` · `POST .../runs/{rid}/cancel`
- `GET  .../projects/{pid}/profile` (latest and approved, plus the diff) · `PATCH .../profile/{prid}` (owner edits) ·
  `POST .../profile/{prid}/approve`

Errors use the existing `KohdaError` shape with stable codes (`github_not_connected`, `repo_not_found`,
`repo_too_large`, `run_in_progress`, `budget_too_high`, …).

## Code layout

```
src/kohda/projects/
  __init__.py         what the package does, in a paragraph
  models.py           Project, Run, Step, Profile (pydantic), statuses
  repository.py       ProjectRepo protocol + Postgres + memory versions (like cloud/repository.py)
  github_source.py    resolve repo/branch/sha, list repos and branches, stream the tarball
  archive.py          safe unpack with limits; secret and binary filtering
  mapper.py           languages, manifests, frameworks, layout, docs
  extractors/         endpoints/, entities/, pages/ — one module per framework, a registry in __init__
  profile.py          the model calls, the structured schema, budget and cost
  indexer.py          chunking and the keyword index
  runner.py           the run: steps, progress, cancel, the semaphore, cleanup, startup recovery
  tools.py            project_search, project_list, project_read for the chat
src/kohda/cloud/routes/projects.py, github.py
src/kohda/cloud/migrations/0006_projects.sql
web/src/features/projects/   ProjectsPage, OnboardDialog (repo + branch pickers), RunProgress, ReviewPage, projectsApi.ts
```

## Tests

- Unit: link parsing, every extractor against small fixture repos (one per framework), the archive unpacker against
  hostile tarballs (symlink, `..`, absolute path, oversize, too many entries), secret filtering, chunking, budget
  stopping, the diff.
- Runner: a fake GitHub source and the scripted model (as the chat tests do): a whole run, a cancelled run, a failed
  download, a budget-stopped run, temp folder gone in every case, startup recovery.
- Postgres tests (with `KOHDA_CLOUD_TEST_DATABASE_URL`): workspace isolation of every query, chunk replacement, search
  ranking.
- Web: vitest for the pickers, the progress view and the review page.
- A manual check the person runs: onboard a real small repo end to end.

## Left to the builder

Exact chunk sizes and ranking weights, the extractor regexes, the progress polling interval, component styling within
the existing design, and which files count as "central" when trimming to the storage cap.
