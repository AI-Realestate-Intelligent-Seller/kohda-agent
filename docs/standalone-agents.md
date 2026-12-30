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

Agents work in web chats and in the chat panel of apps, not in project chats or Slack. They don't run on a schedule.

## In an app's chat panel

An app like the Hub has its own AI agents. They are called "AI agents" there, because "agent" can also mean a person.

- **Admins** (role `admin` or `owner` in the app) see a robot in the chat's header, before the read-aloud button. It opens the AI agents page: make, change, turn on or off, delete. They can also ask for one in the chat.
- **Everyone else** picks an agent in the message box. They don't see its instructions. With no agents, there is nothing to pick.
- A new agent is on for everyone. Turned off, only the admins see it, and other people's chats with it stop.
- A chat keeps its agent. Picking another one starts a new chat.
- An agent can always use the app, as the person who asks: same access, same Confirm. The ticked tools come on top of that.
- The agents belong to that app. The workspace's own agents never show there, and the app's never show on Kohda's Agents page. An admin who is also an owner or admin of the workspace in Kohda (same verified email) can copy theirs into the app.
- Limit: 100 per app.

## Setup

Apply migrations `0019_agents.sql` and `0026_app_agents.sql` with `uv run kohda-cloud migrate`. There are no new keys.

## Code map

- `src/kohda/agents/`: `models.py`, `repository.py`, `service.py` (who may do what), `chat.py` (the chat's tools and the tool limit), `ready.py` (the ready-made agents).
- `src/kohda/cloud/routes/agents.py`: the Agents page's API. `POST /ask` takes `agentId` for a new chat.
- `src/kohda/graph/builder.py`: offers only the working agent's tools and refuses the rest.
- `web/src/features/agents/`: the page, the form, versions and the chat box's picker.
- Tests: `tests/projects/test_agents_api.py`, `test_agents_chat.py`, `test_agents_postgres.py`.
