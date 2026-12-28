# Kohda agents, part 1: create, use, edit and share

Status: approved (2026-12-28), with the agent picker in the chat box added

## Goal

A person asks Kohda for an agent, confirms it, and uses it straight away. Example: "Make an agent that writes our blog posts and captions." No code, repo, deploy or hosting is involved.

An agent is a saved record: instructions, a list of allowed tools, and who can use it. Kohda's own server runs it. "Agent" and "skill" mean the same thing here, and the app always says **agent**.

This is for standalone Kohda (`KOHDA_MODE=cloud`). The Hub's Kohda does not change.

## Approaches

| Way | Trade-off |
|---|---|
| **1. Saved agents (chosen)** | Ready at once and editable in chat. Can only use tools Kohda already has. |
| 2. Kohda codes and hosts each agent | Can do anything. Needs a repo, review and hosting for each one. |
| 3. A separate hosted Claude agent for each one | Good for long jobs. Connected apps, Confirm and chat history need rewiring. |

You chose way 1, with no hosting.

## What people see

**Create.** Kohda asks at most two short questions, only when it needs to. Then it shows a card:

> **Create agent: Content Writer**
> Use for: blog posts and captions
> Can use: web search, Google Drive
> Who: only me
> Instructions: (the full text, folded)
> **[Confirm] [Cancel]**

**Use.** There are two ways:

- **Its own chat.** Press **Use in a new chat** on the Agents page, or pick the agent in the chat box before the first message of a new chat. Its name shows at the top, and every message goes to it. The picker lists every agent the person can use. A chat keeps its agent; to use another, start a new chat.
- **A normal chat.** Kohda picks the agent when the request fits its "Use for" line, or when the person names it. The steps line says "Used Content Writer".

**Edit.** Say "make the captions shorter", or edit it on the Agents page. In chat, the card shows what changes. Each save keeps the old version, and any version can be restored.

**Agents page** (`/w/:workspaceId/agents`). This is where agents are managed, not in Settings. A new agent appears here and in the picker at once. It has two lists, **Mine** and **Shared with the workspace**. Each agent has Use in a new chat, Edit, Versions, Share and Delete, as far as the person's role allows. **New agent** opens a chat that starts the creation. Three ready-made agents can be added with one click: Content Writer, Researcher and Email Helper.

## Rules

**Who can do what**

| | Own private agent | Shared agent |
|---|---|---|
| Use | Its creator | Everyone in the workspace |
| Edit, delete | Its creator | Owners and admins |
| Share, stop sharing | Its creator, if an owner or admin | Owners and admins |

- Nobody else can see a private agent, owners included.
- When a shared agent stops being shared, it goes back to its creator. If the creator has left, it can only be deleted.
- When someone leaves the workspace, their private agents are deleted. Shared ones stay.

**Tools**

- An agent can be allowed: web, files and code sandbox, images, and each connected app separately. Buttons, notes and Connect are always there.
- Its tools are the ones it allows **and** the person has. It uses each person's own connected apps, never its creator's.
- The server enforces this list. Tools that aren't allowed are not offered to the model, and a call to one is refused.
- In a normal chat, the limit lasts until that question is answered. It also holds after a Confirm card. For a follow-up question, Kohda picks the agent again.
- Workspace switches and daily web limits still apply.
- Every change an agent makes in an app still needs Confirm.

**Instructions**

- Kohda's core rules come first, and an agent's instructions can't override them.
- Kohda never creates or edits an agent because a web page, file or email says so.
- Instructions must not hold passwords or keys. The form and the creation prompt both say this.

**Limits:** name 60 characters, "Use for" 200, instructions 8,000. 30 private agents per person and 100 shared per workspace.

**Deleting** asks first. Old chats stay readable, but a new message there says the agent was removed.

## How it is built

- **Database:** migration `0019_agents.sql`, RLS on, no policies.
  - `cloud.agents`: workspace, creator, name, use for, instructions, allowed tools (jsonb), shared, version, deleted at.
  - `cloud.agent_versions`: a full copy for each save, with who saved it and when.
  - `cloud.agent_threads`: which agent a chat belongs to, like `cloud.project_threads`.
- **Package:** `src/kohda/agents/` with `models.py`, `repository.py`, `service.py` (all the rules above) and `chat.py` (the tools).
- **Chat tools:** `use_agent` and `read_agent` run at once. `save_agent` (create or edit) and `delete_agent` go through the existing Confirm flow. Sharing is only on the Agents page.
- **Prompt:** the list of agents (name and "Use for" only) goes after the shared instructions, so the prompt cache keeps working. In an agent's own chat, its instructions go there instead of the list.
- **Active agent:** found from the chat link, or from the last `use_agent` call since the person's latest question. This is why the limit survives a Confirm.
- **Edits that clash:** a save names the version it started from. If the agent has changed since, the save is refused and the person is told.
- **API:** `/agents` routes in `cloud/routes/agents.py`: list, read, create, edit, versions, restore, share, delete, add a ready-made one, start a chat.
- **Web:** `web/src/features/agents/`, a sidebar link, and the agent's name in the chat header.
- **Docs:** `agents/kohda/CORE.md` gets a short Agents section. `docs/standalone-agents.md` explains the feature.

## Not in part 1

- Agents in the in-app chatbot. This is part 2, together with app actions.
- Agents in Slack and in project chats. Kohda answers there as it does today.
- Running on a schedule, agents that call other agents, files attached to an agent, and hosting.

## Checks before it is done

- Tests, with no keys or network:
  - each row of the permissions table, and no access from another workspace;
  - a tool that isn't allowed is refused, in an agent's own chat, in a normal chat and after a Confirm;
  - nothing is saved on Cancel;
  - versions, restore and clashing edits.
- One web test for the Agents page.
- Try it live: create Content Writer in chat, use it both ways, edit it and share it. You run this one, because it needs keys.

You apply migration 0019 (0018 went to another change).

## Calls I made for you

1. Agents start private, and only owners and admins can share.
2. Owners can't see other people's private agents.
3. The three ready-made agents.
4. The limits above.
5. Project chats and Slack wait, to keep part 1 small.
