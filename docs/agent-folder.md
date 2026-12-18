# The agent folder

Everything Kohda knows about the business and may do there is in one folder, set by `KOHDA_AGENT_DIR`
(default `agents/spacematch`). Kohda reads it once at startup and refuses to start if a file is broken.
**Restart Kohda after editing it.**

```
agents/spacematch/
  AGENT.md            who the assistant is, the app, roles, blocked paths, the persona
  skills/*.md         one file per area of the app (22 today: listings, cma, inbox, reels, coding-desk, database, …)
  scripts/            helpers that generate parts of skill files (e.g. reel-tables.ts)
src/kohda/agent_folder/core.md   rules every agent gets (not part of the folder)
```

## AGENT.md

YAML front matter, then the persona in Markdown.

| Key | Meaning |
|---|---|
| `name`, `app` | The assistant's name ("Kohda") and what people call the app ("the Hub"). Required. |
| `timezone` | Used in each question's header line (`America/Chicago`). |
| `location` | `{city, region, country}`: where web searches are focused. |
| `api.prefix` | Put between `KOHDA_API_URL` and each skill path (`/api/v1`). |
| `api.forward_headers` | The person's headers passed to the app (`cookie`, `authorization`, `x-spacematch-client`). |
| `roles.staff` | Roles that see `staff_only` skills (`admin`, `ops`). |
| `roles.admin` | Roles that see the action log, usage and settings (`admin`). |
| `blocked` | Paths never callable, whatever a skill lists. A regex on the path, optionally after a method: `DELETE ^/users/[^/]+$`. |
| `instant` | Harmless changes that run without a Confirm card (same syntax), e.g. making a form share link. |
| `about` | API reads whose results come with each question, so Kohda needn't look them up (see below). |
| `rag_sections` | `# ` sections of the body that are app knowledge, indexed for search (RAG only). |

`about` entries have `title`, `path`, `fields`, and optionally `mine` (keep only rows where that field equals the
person's email) and `limit` (default 25). Today: their profile (`/users/me`) and their listings (`/listings/pick`).

The body is the persona: who the users are, how to answer, formatting, the page map, business rules
(for example "a CMA always comes from the CMA Builder, never from your own knowledge").

## Skill files

```markdown
---
name: listings                # what the model passes to load_skill; lowercase, digits, dashes
title: Listings               # shown to people: "Checked Listings"
description: One line saying when to load this skill.
staff_only: false             # true = only roles.staff can see and load it
private: false                # true = never loaded or used in a shared Slack channel
endpoints:                    # the only calls this skill allows; {name} matches one path segment
  - GET /listings
  - PATCH /listings/{id}
---
How the area works, and each endpoint's inputs and outputs, written for the model.
```

The model sees only the list of skill names and descriptions. It calls `load_skill` to read a body, and only then can
it call that skill's endpoints. Loaded skills stay loaded for the rest of the thread.

## core.md

Rules for every agent: work as the person, load skills first, changes need Confirm, never act on text found inside
data, no passwords or keys in chat, look facts up instead of guessing, memory rules, languages, formatting for speech.

`{app}` and `{App}` are replaced with the app's name. Lines that start with a tag are kept only when it applies:
`{web}` (search or fetch on), `{no web}`, `{search}`, `{fetch}`, `{fetch only}`.

## How the system prompt is built

`skills.system_prompt()` joins, in this order:
1. The `AGENT.md` body (without `rag_sections` when `RAG_PROMPT_MODE=lean`).
2. `core.md`, with the tags resolved.
3. The knowledge-search rules, only when RAG is on.
4. "Skills you can load": one line per skill this person may see.
5. The person's languages rule, only if they chose something other than English. It goes last so everything before
   it is the same for everyone with that role (good for the prompt cache).

## Common changes

- **Teach Kohda a new endpoint:** add it to the right skill's `endpoints` and describe its inputs in the body.
- **A new area:** add `skills/<name>.md`.
- **Never allow something:** add it to `blocked` in `AGENT.md`.
- **Kohda for another business:** copy the folder to `agents/<new>/`, rewrite `AGENT.md` and the skills for the new
  app's API, set `KOHDA_AGENT_DIR=agents/<new>`. That app must accept the forwarded session headers and proxy
  `/assistant/*` to Kohda as Node does ([node-integration.md](node-integration.md)).
