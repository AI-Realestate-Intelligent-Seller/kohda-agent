# Following one Kohda question from the browser to Claude and back

The pasted trace contains **one question** (`a52952`, lines 26–252) and **five status reads**. The question continues an existing chat. Claude returned text with a request to display buttons. The server completed the stream in **19.56 s** with 28 visible messages and no pending confirmation.

Log line numbers below count the first GET as line 1. Python paths start at [kohda/src/kohda](../src/kohda/). Use function names to navigate across revisions. Some trace locations point at decorators, and the graph line numbers have shifted in this checkout.

## Read the trace

`[a52952]` identifies one HTTP request. The thread ID identifies a conversation across requests. Follow the bracketed ID even when timestamps from other requests appear between its lines. In [core/trace.py](../src/kohda/core/trace.py), `traced()` prints entry ┌, arguments │ and return └. Indentation shows nesting. A parent's duration includes its children. `dict{messages[28], pending[0]}` summarizes the shape of a result. It does not print the answer.

| Request | What happened | Duration |
|---|---|---:|
| 124465 | GET /status before the question, 24 used | 475 ms |
| a52952 | POST /ask from 16:12:28.550 to 16:12:48.115 | 19.56 s |
| 554450 | GET /status during /ask, already 25 used | 512 ms |
| f5f981 | GET /status just after /ask, 25 used | 436 ms |
| 07319b | Later GET /status, 25 used | 501 ms |
| 53a91a | Last GET /status, 25 used. Paste ends at route return | 601 ms at route |

## 1. Where the requests start

The browser and Node steps below come from the repository. The pasted logs start inside Python, so they cannot establish the trigger for every status refresh.

```mermaid
sequenceDiagram
    participant UI as AssistantPanel.tsx
    participant API as assistantApi.ts
    participant Node as assistant.routes.ts
    participant Py as api/routes/chat.py
    participant S as ChatService
    participant DB as PostgresStore
    UI->>API: ask() calls assistantApi.ask(q, thread?._id, files, setLive)
    API->>Node: streamed() POST /assistant/ask
    Node->>Py: kohdaAnswer() POST /ask
    Py->>S: streamed() starts svc.ask(..., emit)
    S->>DB: add_usage(asked=1)
    Note over Py,DB: Separate GET /status sees 25 while ask is running
    S-->>Py: emit(start) releases first queue.get()
    Py-->>Node: StreamingResponse at +8.79 s
    loop Live updates
        S-->>Py: emit(text or steps)
        Py-->>Node: SSE data
        Node-->>API: Forward event
        API-->>UI: onLive updates setLive
    end
    S-->>Py: thread() returns complete chat
    Py-->>Node: done with thread
    Node-->>API: done
    API-->>UI: fromApi(event.thread) then setThread(next)
    UI->>API: reloadStatus()
    API->>Node: GET /assistant/status
    Node->>Py: kohda() GET /status
```

Open [AssistantPanel.tsx](../../frontend/src/components/assistant/AssistantPanel.tsx#L713), [assistantApi.ts](../../frontend/src/lib/assistantApi.ts#L42), [assistant.routes.ts](../../backend/src/modules/assistant/assistant.routes.ts#L87) and [kohda.client.ts](../../backend/src/modules/assistant/kohda.client.ts#L85) in that order. The panel also uses `useApiData(..., assistantApi.status)` at line 424. Its `finally` calls `reloadStatus()` at line 746, consistent with the check immediately after completion.

## 2. How both routes get their arguments

[main.py](../src/kohda/main.py#L63) → `lifespan()` builds the graph with a model and checkpointer, then stores `ChatService(graph, store)` on `app.state.service`. [api/deps.py](../src/kohda/api/deps.py) supplies the route parameters.

- `c: Who` comes from [api/security.py](../src/kohda/api/security.py#L52) → `caller()`. It verifies the service key, decodes user and forwarded headers and builds a `Caller`. The service uses its ID for ownership and usage, headers for Hub calls and languages for the prompt.
- `svc: Chat` comes from `chat_service(request)`. This returns the service created at startup.

[api/routes/chat.py](../src/kohda/api/routes/chat.py#L15) → `status()` calls [chat/service.py](../src/kohda/chat/service.py#L178) → `ChatService.status()`. [chat/rules.py](../src/kohda/chat/rules.py#L63) → `current()` reads `PostgresStore.saved_rules()` for the effective limits. [storage/store.py](../src/kohda/storage/store.py#L181) → `PostgresStore.questions_today()` sums `asked` in `kohda.usage` over the **previous 24 hours**. The response contains `enabled`, `name`, `dailyLimit` and `usedToday`. This path never calls Claude.

## 3. Follow a52952 through ChatService.ask()

| Log lines | Code to open | What the next step receives |
|---|---|---|
| 26–46 | [api/routes/chat.py → ask()](../src/kohda/api/routes/chat.py#L21) and [api/streaming.py → wants_stream(), streamed()](../src/kohda/api/streaming.py#L26) | The Accept header selects server-sent events (SSE). Inner `run()` starts the service in a task. Its `emit` callback is `queue.put_nowait`. Inner `events()` sends queued objects to the client. |
| 47–60 | [chat/service.py → ChatService.ask()](../src/kohda/chat/service.py#L207) | Checks text, API key and applicable limits. `_own()` calls `PostgresStore.get_thread(caller.id, thread_id)`. `graph.aget_state()` supplies history. Counting 13 previous HumanMessages gives question 14 in this chat. |
| 61–72 | `ChatService._close_open_calls()` then `PostgresStore.add_usage()` | Checks for unanswered tool calls from a prior turn. The trace does not establish that repairs were needed. The first usage write records `asked=1`, explaining 24 → 25 before Claude responds. |
| 73–97 | Separate request `554450` | Skip this block when following the question. Resume at line 98. |
| 98–113 | [chat/context.py → said_before(), with_recent()](../src/kohda/chat/context.py) and [rag/runtime.py → Rag.memory_block()](../src/kohda/rag/runtime.py#L68) | Finds context already present. Combines relevant personal notes with up to eight other chat titles from `PostgresStore.list_threads()` (30 rows returned). |
| 114–128 | [chat/about.py → about_person()](../src/kohda/chat/about.py#L50) calls [hub/client.py → get_json()](../src/kohda/hub/client.py#L70) | Concurrent GETs to `/users/me` and `/listings/pick` both return 200. Only changed profile or memory blocks go into `known`. |
| 129–145 | [attachments/images.py → look()](../src/kohda/attachments/images.py#L74), [attachments/files.py → read()](../src/kohda/attachments/files.py#L134), `Rag.auto_context()` | Zero attachments. No knowledge passages added. Personal memory succeeded independently. The trace cannot distinguish a skipped search from no matches. |
| 146–168 | [chat/service.py → _run(), _ctx(), _stream()](../src/kohda/chat/service.py#L80) | `HumanMessage` carries time, identity, changed context and question text. `_ctx()` rereads rules for web budgets and allowed sites. `_stream()` passes payload and context to `graph.astream()`. |

## 4. Why Claude ran once

Inside [graph/builder.py](../src/kohda/graph/builder.py), the functions below are nested inside `build_graph()`. Solid arrows follow this request. Dotted arrows show other possible routes.

```mermaid
flowchart TD
    A["ChatService._stream() → graph.astream()"] --> B["build_graph.agent()"]
    B --> C["build_graph.answer()"]
    P["agent_folder/skills.py<br/>system_prompt() + language_rule()"] --> C
    H["rag/memory/summarize.py<br/>compress() → 87 messages"] --> C
    C --> D["model.bind_tools(...).ainvoke(...)<br/>Claude returns AIMessage"]
    D --> E["PostgresStore.add_usage()<br/>asked = 0, token accounting"]
    E --> F{"build_graph.after_agent()"}
    F -->|tools| G["build_graph.tools()<br/>show_buttons → clean_buttons()"]
    F -. pause_turn .-> B
    F -. plain reply .-> I["__end__"]
    G --> J{"build_graph.after_tools()"}
    J -->|halt = true| I
    J -. more work .-> B
    I --> K["PostgresStore.touch()"]
    K --> L["ChatService.thread() → present() → done"]
```

- **Lines 169–200.** [agent_folder/skills.py](../src/kohda/agent_folder/skills.py#L234) builds instructions. [rag/memory/summarize.py](../src/kohda/rag/memory/summarize.py#L51) prepares history for the model. The 87 entries can include internal tool traffic. The second usage write records model consumption with zero additional questions.
- **Lines 201–224.** Claude requested only `show_buttons`. With reply text present and the button call successful, `tools()` sets `halt=True`. `after_tools()` returns `__end__`. No GitHub code tool ran in this turn. The log does not show the complete answer or button labels.
- **Lines 225–252.** `_run()` calls `touch()` in its finally block. [ChatService.thread()](../src/kohda/chat/service.py#L190) rechecks ownership, loads graph state and calls `PostgresStore.thread_actions()` (nine records). [chat/presenter.py → present()](../src/kohda/chat/presenter.py#L174) formats live updates with `live=True` during the graph, then formats the complete history with actions. The final result has 28 displayed messages and zero pending actions. `run()` wraps it in `done`.

## 5. Where the 19.56 seconds went

Elapsed times below are consecutive wall-clock intervals, rounded independently.

| Clock interval | Seconds | What is visible |
|---|---:|---|
| 16:12:28.550–37.339 | 8.79 | Route returns StreamingResponse after the first event. Includes ownership, history checks, usage, memory (~2.32 s) and profile. |
| 37.339–39.111 | 1.77 | Context finishes and graph reaches the agent. |
| 39.111–42.386 | 3.28 | Agent entry through answer return, including prompt and model invocation. |
| 42.386–42.696 | 0.31 | Model usage write, graph routing, buttons and live formatting. |
| 42.696–45.818 | 3.12 | Last live formatting to stream completion. No detailed timing inside this gap. |
| 45.818–48.115 | 2.30 | Thread timestamp update, final thread load and request completion. |

The route's 8.79 s measures readiness to stream. The first event is `start`. The first visible text time is unknown. To investigate latency, time individual `graph.aget_state()` calls, graph iteration and checkpoint writes, and record the first nonempty `text` event. The trace alone cannot assign the unexplained gaps to PostgreSQL or Claude.
