# The agent graph and its tools

`graph/builder.py` builds a small LangGraph graph with two nodes:

```
START → agent ──(tool calls)──► tools ──► agent … ──(plain answer)──► END
                                  │
                                  └─ a change was proposed: interrupt(), wait for Confirm / Cancel
```

- **agent** calls Claude with the system prompt, the tools and the history. It records token usage after each call.
  If Anthropic stops with `pause_turn` (a long web search), the graph calls it again.
- **tools** handles every tool call of the last reply, then goes back to `agent`, or ends when `halt` is set.
- **State:** `messages` (the chat), `skills` (names loaded so far), `halt`.
- **Context (`Ctx`):** the caller, the store, the thread id, and this question's web allowances. It is passed per run
  and never saved, because it carries the person's session headers.
- Steps per question are capped: `recursion_limit = KOHDA_MAX_STEPS * 2 + 2`. For the last one, tools are off
  and Kohda answers with what it has. It lists what is still open, and "continue" carries on.

## Tools

The same tool list goes to everyone, so the prompt cache stays warm.

| Tool | What it does |
|---|---|
| `load_skill(name)` | Returns the skill's body and adds it to `skills`. Unknown or not allowed for this person → error text. A `private` skill is refused in a shared Slack channel. |
| `api_read(path)` | A GET on a path from a loaded skill. Runs at once. Independent reads run in parallel. |
| `api_action(method, path, body?, summary)` | A POST, PUT, PATCH or DELETE from a loaded skill. Becomes a proposal and waits for Confirm, unless `AGENT.md` lists it as `instant`. |
| `show_buttons(buttons)` | 1–12 buttons under the reply. Each has a `label` and exactly one of `reply`, `open` (a `/page` or `https://` link), `copy`, `text`, `email` (+ `subject`). |
| `remember(note)` / `forget(note_id)` | Notes about the person kept across chats (max 60, 300 characters each). |
| Web search, web fetch | Anthropic's own server tools, only when the admin allows them ([below](#web-search-and-fetch)). |
| `search_knowledge`, `get_document`, `search_memories` | Only when RAG is on ([kohda-rag/tool-integration.md](kohda-rag/tool-integration.md)). |

Every `api_read` and `api_action` is checked by `skills.check()` before anything runs:
1. The method is known and the path starts with `/`, with no `..` or `//`.
2. The path isn't `blocked` in `AGENT.md`.
3. A **loaded** skill lists it (in a shared Slack channel, not a `private` one). If an unloaded skill lists it, the error says which one to load.

Errors go back to the model as plain sentences, so it can fix the call or tell the person.

## Confirm, step by step

1. `api_action` passes the checks. Its summary must be 5–300 characters and its body a JSON object.
2. Any `"$new_uuid"` in the body becomes a UUID derived from the tool call id, so a replay creates the same id and an
   order is never placed twice.
3. The proposals are saved in `kohda.actions` as `pending` (an idempotent insert), then the node calls `interrupt()`.
4. The chat shows a Confirm card: the skill title, the summary, and the body as readable fields.
5. **Confirm**: `service.confirm` moves `pending → running` in one SQL statement (two taps can't both claim it) and
   resumes the graph. LangGraph replays the `tools` node from the top. The interrupt returns `confirm`, and each
   claimed action runs in order, as the person. Each row ends `done` or `failed` with the app's answer.
6. **Cancel**: rows become `cancelled`, the model is told nothing changed, and Kohda replies "Okay, I didn't change anything."
7. **Asking something else** while a card waits: rows become `expired` and the model is told so.

Reads and notes from the same turn run only after the decision, so a replay never repeats an instant change.

## Other turn rules

- Buttons are never the whole answer. If `show_buttons` comes before any words, the model is told to write the
  answer first. A turn that ends with buttons after words stops there.
- API results are trimmed before Claude sees them (`api.compact`): keys that look secret are dropped
  (`token`, `password`, `cookie`, …), long lists are capped, long strings are cut, and the total is cut at 40,000 characters.
- After a confirmed change, the "about" cache for that person is cleared, so the next question sees fresh data.

## Web search and fetch

Turned on and limited by the admin settings ([configuration-and-deploy.md](configuration-and-deploy.md)):
- Search: Anthropic `web_search`, at most `searchesPerQuestion`, focused on `AGENT.md`'s `location`, and capped per day.
- Fetch: Anthropic `web_fetch`, at most `fetchesPerQuestion`, up to 25,000 tokens a page. It can only open links the
  person wrote or the search found, never links inside app data.
- Site list: `any`, `only` these sites, or `block` these sites, for both.
- Anthropic filters results with code in a short-lived container. The container id is sent back while it lives. After
  it expires, earlier search results are left out of the history and only the words stay.
- If Anthropic refuses the web tools (turned off in the Claude Console, or a site list it doesn't allow), Kohda
  answers without them instead of failing.

## The model

`main.make_model()`: `ChatAnthropic` with `KOHDA_MODEL` (default `claude-opus-5-5`), `KOHDA_EFFORT`, 16,000 max tokens,
adaptive thinking, and 2 retries. `prefix_mismatch_behavior: drop_block` drops old thinking when a saved chat meets
newer instructions after a deploy. Requests otherwise only grow at the end, so the prompt cache
(`cache_control: ephemeral`) stays valid.
