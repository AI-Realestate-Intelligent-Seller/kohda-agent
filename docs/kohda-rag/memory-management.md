# Memory management

Kohda has three layers of memory.

| Layer | What | Where | Switch |
| --- | --- | --- | --- |
| Short-term | The current conversation | LangGraph checkpoints in `kohda.*` (unchanged) | always |
| Conversation summary | A summary that replaces the start of a long chat | `ai.conversation_summaries` | `RAG_SUMMARIES_ENABLED` |
| Long-term | Notes about one person ("I work Evanston", "send me drafts in Urdu") | `ai.memories` | `RAG_MEMORY_ENABLED` |

## Long-term notes (`RAG_MEMORY_ENABLED=true`)

Without the flag, Kohda keeps using `kohda.memories` and sends every note with each question (the previous behaviour).
With it:

- `remember` / `forget` write to `ai.memories`. Each note is embedded, and only the notes relevant to the question
  (top `RAG_MEMORY_TOP_K`) are sent, with a count of the others; `search_memories` finds the rest. Greetings and very
  short messages don't spend an embedding: the most recent notes are used.
- The same note twice is stored once (hash). A near-identical note (cosine ≥ 0.92) replaces the old wording, so
  corrections supersede what they contradict when phrased alike; otherwise Kohda is told to forget the old note.
- At most 200 notes per person. Notes can expire (`RAG_MEMORY_RETENTION_DAYS`, or per note).
- Scope is always one person in one organization (`user_id` from the authenticated caller).
- **Never in a shared Slack channel**: memory is neither read nor written there (`Scope.memory` is false for
  `slack_channel`), so one person's notes can't surface in front of others. DMs are fine.
- **Never stored**: anything that looks like a password, API key, token, private key, card number or social security
  number (`memory.refuse()`); Kohda tells the person it wasn't kept.
- Only what the person says in their own conversation becomes a memory. Nothing is promoted from retrieved documents
  or web pages.

People manage their notes by asking Kohda ("what do you remember about me", "forget that"), or on
Admin panel › Team › Knowledge › My memory (edit, delete), backed by `GET/PATCH/DELETE /api/v1/assistant/memories`.
Each person only ever sees their own notes; there is no admin view of other people's memories.

Moving the existing notes: `uv run kohda-rag import-memories` copies `kohda.memories` into `ai.memories` (once; the
same note is skipped on a second run) and leaves the old table untouched. Run it before enabling the flag in an
environment where people already have notes.

## Conversation summaries (`RAG_SUMMARIES_ENABLED=true`)

When a conversation's history passes `RAG_SUMMARY_TRIGGER_TOKENS` (40,000 estimated), the messages before the last
`RAG_SUMMARY_KEEP_TURNS` (6) turns are summarized with `RAG_SUMMARY_MODEL` (default `claude-haiku-5-5`) and the
summary is sent in their place. The cut is aligned to a turn boundary so a tool call is never separated from its
result. The checkpointed history itself is not changed; deleting a conversation deletes its summary.

This is an extra Anthropic call (billed), so it is off by default.
