# Standalone Kohda — Phase 4: coding desk

The coding desk changes an onboarded project's code. It works like the Hub's Coding desk and uses the same engine, Anthropic's Managed Agents. Find it on the project's page, under **Coding desk**.

## How it works

1. **New task.** An owner or admin says what should change, and picks **Merge into**: the project's branch by default, or any other branch of the repository. Kohda starts a sealed AI session: the project's repository is cloned there with **the person's own GitHub token**. The machine can reach package registries only, and it holds no Kohda keys. The AI reads the code, plus the profile from onboarding as a map, and writes a **plan**.
2. **Plan ready.** Press **Build it**, or **Change the plan** to send a new request; the AI then writes a new plan.
3. **Building.** The AI makes the change and runs the repository's own checks. It hands everything back as one file. It never pushes: Kohda commits the change to `kohda/task-<n>-<id>` and opens a **pull request** into the Merge-into branch, as the person who started the task.
4. **Ready to review.** The page shows the summary, the files, the pull request, the repository's CI checks when it has any, and **Open preview**.
   - **Ask for changes** sends the AI back. The pull request gets the new commit.
   - **Approve and merge** squash-merges exactly the commit that was reviewed, as the person approving.
   - **Reject** closes the pull request and deletes the branch.
5. **Cancel** stops a task before review. When a task ends (merged, rejected, cancelled or failed), its session is deleted, together with the clone and the token in it.

## Previews

Kohda makes the preview itself. Before it hands over its work, the AI runs the app in its sandbox and draws the finished pages (`src/kohda/coding/on_machine/preview.py`). Kohda keeps the drawn pages (`src/kohda/coding/previews.py`, migration `0029_previews.sql`).

**Open preview** makes a link, `/preview/<token>`. Anyone with the link can look, without signing in to anything. The link stops after one hour, or as soon as the work is approved, rejected or changed. Open it again from Kohda for a new one.

The pages are only to look at. Links move between the drawn pages. Nothing can be typed, saved or changed, because the pages have no scripts. On a public website the visitor chat works in the preview. In an app for signed-in people, the preview shows where the chat button goes.

**Pages behind a sign-in** get a preview too. The AI fills them with made-up answers (`--answers`), or signs in as a made-up person on its own machine (`--session`). Nobody's account and no real data is used. When a page shows made-up answers, the preview says **with made-up data**.

Work with nothing to see, such as a change to a server, has no preview. The page says why. Drawn pages are deleted after 14 days.

## From chat

In a project's chat, Kohda never pastes edits or says it can't push: a change to the code becomes a coding task.
- **coding_start** starts a task, after Confirm. It can take a branch to merge into.
- **coding_decide** moves a task on, after Confirm: build, change the plan, ask for changes, approve, reject or cancel.
- **coding_status** reports a task's progress, pull request, checks and preview.

The answer that starts, moves on or reads a task shows its **live card**: Plan, Build, Review, Merge, what the AI is doing now, the plan, what changed, **Open preview**, the checks and the pull request. Owners and admins get the buttons there too: Build it, Change the plan, Approve and merge, Ask for changes, Reject, Cancel. Approve and Reject ask once more. Members see the card without the buttons. Each task has one card, under the last answer about it. Slack has the same card in the thread, with buttons (`standalone-phase-6.md`).

Members get only coding_status. A chat outside a project points to Projects › Add a project first.

## Changing Kohda itself

Kohda's developers can have Kohda itself changed, with the same plan, pull request and Approve. There is nothing to onboard: they ask in any normal web chat or in Slack, for example "Add a Notion connection".

- **Who:** put their Kohda sign-in emails in `.env.cloud`, separated by commas, and restart Kohda: `KOHDA_DEVELOPER_EMAILS=ann@example.com,ben@example.com`. Empty means nobody. Everyone else is told that only Kohda's developers can do that.
- **GitHub:** put a GitHub token that can write to Kohda's repository in `KOHDA_SELF_GITHUB_TOKEN`. Then the email is enough, and developers don't connect GitHub for this. Make a fine-grained token for that one repository: **Contents** and **Pull requests** read and write; **Actions**, **Deployments** and **Commit statuses** read. It is used only for Kohda's own repository, never for other projects. Without it, a task uses the developer's own GitHub connection, which then needs write access. Kohda checks the access before a task starts.
- **Which code:** `KOHDA_SELF_REPO` and `KOHDA_SELF_BRANCH` (default `standalone-kohda`). Tasks start from that branch on GitHub and merge into it, so push local work first.
- **Where:** normal web chats, and Slack (a direct message, a mention or `/kohda`). In Slack, only Kohda's developers can press the card's buttons, but everyone in a channel can read the plan, so use a direct message for anything private. If the workspace has projects, say "Kohda" in the message, or pick **Kohda itself** when asked. Not in a project's chat (there, a coding task changes that project), not in a chat with one of your agents (it has only its own tools), and not in an app's chat.
- **Private:** these tasks show only in the developer's chats and the Slack thread they were asked in. The workspace's other people don't see them, and the project list doesn't either.
- **After Approve** the change is on GitHub. The running Kohda gets it once it is updated: pull or deploy, then restart.
- **Database changes** go live with Approve (`src/kohda/coding/migrations.py`); you don't run anything. Kohda first tries the work's new migrations on its real database and takes them back again. If one fails, or removes or renames something, nothing is merged and the card says why. Then it merges, runs them for real and records them, so `kohda-cloud migrate` has nothing left to do. The card names them before you approve, and says afterwards that the database is updated. If that last step fails, it tells you to run `uv run kohda-cloud migrate`.
- **Other projects:** Kohda doesn't run their migrations. The card says so when the work has any. Your deploy runs them, or you do.
- **A new app connection** usually needs an app registered with that service. Its keys go in `.env.cloud`, never in the chat.

## Rules

- Everyone in the workspace sees the tasks. Only owners and admins can start, build, approve, reject or cancel.
- **No spending limit** (your choice). The cost is shown on each task.
- The AI may not change `.github/` or `.env` files.
- No background worker. While a task is working, its page checks the session every 3 seconds. A task nobody is watching catches up the next time someone opens it.
- The coding desk writes to GitHub only on the project's repository. The chat's GitHub tools change only issues and comments.

## Storage

Migration `0007_coding.sql`: `cloud.coding_tasks` (status, plan, summary, files, progress log, branch, pull request, cost). RLS is on, and no token is stored.

Migration `0031_coding_costs.sql` adds what each task cost and how long it took: one entry per step the AI ran (plan, new plan, build, changes, solving a conflict) with its model, tokens, cost, start and end, and when the task ended. The cost comes from the price list per model in `KOHDA_MODEL_PRICES` (`core/config.py`). Older tasks have none of it and show "—".

## Setup steps

1. Apply the migration: `uv run kohda-cloud migrate`.
2. Run `uv run kohda-cloud coding-setup`. It is free: it creates the AI developer and its sealed machine setup at Anthropic, using `KOHDA_ANTHROPIC_API_KEY`. Put the two ids it prints in `.env.cloud` and on Render: `KOHDA_CODING_AGENT_ID` and `KOHDA_CODING_ENVIRONMENT_ID`. Run it again after changing the AI's instructions in `coding/agent.py`.
3. Restart. Each person who starts or approves tasks needs GitHub connected, with push access to the repository.

## Code map

- **Backend:** `src/kohda/coding/`
  - `agent.py`: Managed Agents, the instructions and the submit script.
  - `github.py`: commit, pull request, checks, merge and close.
  - `service.py`: the task's states and the sync.
  - `repository.py`.
  - `costs.py`: each step's tokens, cost and time, and the totals.
  - Routes in `cloud/routes/coding.py`; the Analytics page's in `cloud/routes/analytics.py`.
  - The CLI command in `cloud/cli.py`.
- **Web:** `web/src/features/coding/` (`CodingDesk.tsx` in `ProjectPage.tsx`; `CodingCard.tsx`, the live card, in the chat; `CostBreakdown.tsx`, the totals and the cost per step). The Analytics page is `web/src/features/analytics/`.
- **Tests:**
  - `tests/projects/test_coding_desk.py`: a fake session and a fake GitHub.
  - `tests/projects/test_coding_costs.py`: costs, times, a project's totals and the Analytics API.
  - The Postgres part is in `test_projects_postgres.py`.

## Not yet

Screenshots or voice in the new-task form, the way the Hub's desk does them.

## Tasks across repos

When a project has more than one repo, one task's AI session gets all of them: the main one at `/workspace/repo`, the others at `/workspace/<name>`. `submit.py` hands over the changes of each.

- Each changed repo gets its own pull request on the same `kohda/task-<n>-<id>` branch name (the id keeps two projects that share a repo apart). Kohda only writes to the project's own repos.
- **Approve** merges the other repos first (usually the backend), then the main one. If a merge fails, the ones already merged stay merged, and Approve can be pressed again.
- **Conflicts.** If newer code clashes with the work, Approve doesn't fail: the AI brings the newest code into its work, solves the conflict, runs the checks again and hands it back. The person looks at it and approves again. After 3 times a person has to decide.
- **Reject** closes every pull request and deletes the branches.

