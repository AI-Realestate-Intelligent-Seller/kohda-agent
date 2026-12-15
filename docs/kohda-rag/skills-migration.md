# Skills migration

Goal: keep what Kohda must always know in the prompt, and move reference knowledge to search, without changing any
behaviour that works today.

## How the prompt is built

`skills.system_prompt()` = `core.md` (rules, Confirm workflow, tool use) + AGENT.md (who Kohda is, business rules,
"Answering", "Hub pages") + the list of skills. A skill's body and endpoint list load only when the model calls
`load_skill(name)`.

## Classification

| Part | Kind | Decision |
| --- | --- | --- |
| `core.md` | Safety rules, Confirm/approval flow, tool contracts | **Stays in the prompt.** Never retrieved (retrieved text is untrusted). |
| AGENT.md front matter (`api`, `roles`, `blocked`, `instant`) | Permissions and configuration | **Stays in code/config.** Not indexed. |
| AGENT.md persona and "Answering" | Behaviour and tone | **Stays in the prompt.** |
| AGENT.md "Hub pages" | Application knowledge (what each page does, where things are) | **Indexed** (`rag_sections: [Hub pages]`) into `hub-help`. Removed from the prompt only in `RAG_PROMPT_MODE=lean`. |
| Each skill's front matter (endpoints, methods, `staff_only`) | Executable tool definitions | **Unchanged.** `load_skill` still returns them; the model needs exact endpoints. |
| Each skill's body (how a module works, field meanings, procedures) | Reference knowledge | **Indexed** into `hub-help` (staff-only skills as `staff`), and still returned by `load_skill`. |

21 skills are indexed this way: appointments, clients, cma, coding-desk, connectors, documents, forms, help, images,
inbox, lead-desk, learning, listings, marketing, new-leads, news-feedback, profile, reels, resources, team-admin, today
(coding-desk, lead-desk, new-leads and team-admin are `staff_only`).

## Why only "Hub pages" moves

Measured with the character estimate (`len / 4`) on the current files:

| Prompt | Agent | Staff |
| --- | --- | --- |
| Before (RAG off) | 16,129 chars ≈ 4,032 tokens | 17,135 chars ≈ 4,283 tokens |
| RAG on, `full` | 17,108 chars ≈ 4,277 tokens | 18,114 chars ≈ 4,528 tokens |
| RAG on, `lean` | 15,932 chars ≈ 3,983 tokens | 16,938 chars ≈ 4,234 tokens |

The knowledge rules add ≈ 245 tokens; lean mode saves ≈ 295 tokens, so lean is ≈ 1% smaller than today and `full` is
≈ 6% larger. The prompt is already small because skills load on demand. RAG's benefit here is grounded answers over
listing history, CMA reports and procedures, not prompt size. Each question that retrieves adds its context (mean
≈ 1,420 tokens in the first evaluation run). These are estimates, not Anthropic token counts.

## Rolling out lean mode

1. Index skills: `uv run kohda-rag sync skills`.
2. Check page questions in the admin Search playground ("where do I change my headshot").
3. Set `RAG_PROMPT_MODE=lean`. Switch back to `full` at any time; nothing else changes.

To move another AGENT.md section later, add its heading to `rag_sections` and re-sync skills. Don't move anything that
states a rule or permission.
