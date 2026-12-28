# Agents

An agent is Kohda set up for one job: saved instructions, the tools it may use, and who can use it. It runs on Kohda's own server. Nothing is deployed or hosted for it. "Skill" means the same thing.

## Using agents

- **Make one:** ask in a normal chat ("Make me an agent that writes our captions"), or press **New agent** on the Agents page. Kohda shows a card with the full instructions, and nothing is saved until you press Confirm.
- **Use one:** press **Use in a new chat** on the Agents page, or pick it in the chat box of a new chat. That whole chat is then with the agent. In a normal chat, Kohda also picks an agent when a request fits its "Use for" line.
- **Change one:** ask in chat, or press Edit on the Agents page. Old versions are kept under **Versions**.
- **Share one:** owners and admins only, on the Agents page.

## Rules

- A private agent is visible to its creator only, not even to the workspace's owner. A shared one is used by everyone, and changed or deleted by owners and admins.
- An agent has only the tools ticked for it, and only those the person has too. Apps are the person's own connected ones. The server checks this on every call, whatever the instructions say.
- In a normal chat, the limit lasts until that question is answered, also after a Confirm. One agent works per question.
- Changes in apps still need Confirm.
- When someone leaves the workspace, their private agents are deleted. Shared ones stay.
- A chat with a deleted agent can be read, but not continued.
- Limits: 30 private agents per person, 100 shared per workspace, 8,000 characters of instructions.

Agents work in web chats only for now, not in project chats, Slack or the chat panel in apps. They don't run on a schedule.

## Setup

Apply migration `0019_agents.sql` with `uv run kohda-cloud migrate`. There are no new keys.

## Code map

- `src/kohda/agents/`: `models.py`, `repository.py`, `service.py` (who may do what), `chat.py` (the chat's tools and the tool limit), `ready.py` (the ready-made agents).
- `src/kohda/cloud/routes/agents.py`: the Agents page's API. `POST /ask` takes `agentId` for a new chat.
- `src/kohda/graph/builder.py`: offers only the working agent's tools and refuses the rest.
- `web/src/features/agents/`: the page, the form, versions and the chat box's picker.
- Tests: `tests/projects/test_agents_api.py`, `test_agents_chat.py`, `test_agents_postgres.py`.
