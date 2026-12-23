# Kohda docs

Kohda is the assistant inside SpaceMatch Agent Hub. It answers questions and makes changes in the Hub through the
Hub's own API, always as the person asking, and changes nothing until they tap **Confirm**.

It is a separate Python service (FastAPI + LangGraph + Claude). The Hub's Node backend is its only caller, and the
Hub chat, Slack and the Coding desk all reach it that way.

## Read in this order

| File | What it covers |
|---|---|
| [architecture.md](architecture.md) | The parts, how one question flows through them, where state lives |
| [agent-folder.md](agent-folder.md) | `AGENT.md`, skill files and `core.md`: what Kohda knows and may do |
| [agent-graph.md](agent-graph.md) | The LangGraph loop, the tools, Confirm, web search and fetch |
| [http-api.md](http-api.md) | Kohda's routes, headers, streaming events, errors, the chat JSON |
| [attachments.md](attachments.md) | Images and documents people attach to a question |
| [data-and-storage.md](data-and-storage.md) | The `kohda` Postgres schema, checkpoints, memory, usage and cost |
| [node-integration.md](node-integration.md) | The Node side: the proxy, uploads, voice, Slack, the Hub pages |
| [security.md](security.md) | Who Kohda trusts, and every guard against misuse |
| [configuration-and-deploy.md](configuration-and-deploy.md) | Settings, running locally, tests, Docker and Render |
| [theme-installation.md](theme-installation.md) | The chat panel in the app's own colors: `kohda-theme scan`, `THEME.md` |
| [install-in-another-app.md](install-in-another-app.md) | Putting this Kohda into another app: its backend proxy, chat panel and agent folder. Hand it to an AI agent with a copy of `kohda/`. |
| [rebuild-spec.md](rebuild-spec.md) | A build brief: hand it to an AI agent to rebuild the same system |

Knowledge search (RAG), which is off by default, has its own folder: [kohda-rag/](kohda-rag/architecture.md).

## Words used in these docs

- **The app** or **the Hub**: the business app Kohda works in (today SpaceMatch Agent Hub).
- **Node** or **the backend**: the Hub's Express backend (`backend/`). It signs people in and proxies to Kohda.
- **Skill**: one Markdown file describing one area of the app and the API calls Kohda may make there.
- **Thread**: one conversation.
- **Proposal** or **action**: a change Kohda wants to make, waiting for Confirm.
- **Caller**: the signed-in person a request is for.
