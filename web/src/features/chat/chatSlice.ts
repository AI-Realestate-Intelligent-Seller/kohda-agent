import { createAsyncThunk, createSlice } from "@reduxjs/toolkit";

import { workspaceHeaders } from "@/api/baseApi";
import { errorMessage } from "@/api/errors";
import { streamAnswer } from "@/api/sse";
import type { Attachment, Live, PendingChange, Thread } from "@/api/types";
import { chatApi } from "@/features/chat/chatApi";
import { callWithFiles } from "@/features/files/handover";

/**
 * The answer being written right now. Finished threads live in RTK Query's cache (chatApi.thread); while Kohda is
 * answering, its text and steps so far live here, next to the question that was asked.
 */
type ChatState = {
  status: "idle" | "answering" | "failed";
  threadId: string | null; // null = a new chat
  question: string | null;
  questionFiles: Attachment[];
  live: Live;
  error: string | null;
  opened: string | null; // a new chat Kohda just saved: the new-chat page moves to it
  running: string | null; // the chat Kohda is answering in, once it has started
  stopping: boolean; // Stop was tapped
  editId: string | null; // the sent message this question replaces, with everything after it
};

const initialState: ChatState = {
  status: "idle",
  threadId: null,
  question: null,
  questionFiles: [],
  live: { text: "", steps: [] },
  error: null,
  opened: null,
  running: null,
  stopping: false,
  editId: null,
};

export type AskArg = {
  workspaceId: string;
  threadId: string | null;
  text: string;
  attachments?: Attachment[];
  /** A new chat about this project (an existing chat keeps the project it started with). */
  projectId?: string | null;
  /** A new chat with this agent (an existing chat keeps the one it started with). */
  agentId?: string | null;
  /** A sent message in threadId to replace with this text. Its files stay with it. */
  editId?: string;
};
type ConfirmArg = { workspaceId: string; threadId: string; pending?: PendingChange[] };

/** Both answer routes end the same way: the finished thread goes into the cache and the thread list is refreshed. */
function finish(dispatch: (a: unknown) => unknown, workspaceId: string, thread: Thread) {
  dispatch(chatApi.util.upsertQueryData("thread", { workspaceId, threadId: thread.id }, thread));
  dispatch(
    chatApi.util.invalidateTags([
      { type: "Threads", id: workspaceId },
      { type: "Status", id: workspaceId },
      { type: "Files", id: workspaceId }, // Kohda may have made files
      { type: "Agents", id: workspaceId }, // or an agent
    ]),
  );
  return thread;
}

type Dispatch = (a: unknown) => unknown;

/** Stop, tapped before Kohda had even started: passed on as soon as it has. */
const started = (dispatch: Dispatch, getState: () => unknown, workspaceId: string) => (threadId: string) => {
  dispatch(answerStarted(threadId));
  if ((getState() as { chat: ChatState }).chat.stopping) void sendStop(dispatch, workspaceId, threadId);
};

async function sendStop(dispatch: Dispatch, workspaceId: string, threadId: string) {
  const sent = dispatch(chatApi.endpoints.stopAnswer.initiate({ workspaceId, threadId })) as {
    unwrap: () => Promise<unknown>;
  };
  await sent.unwrap().catch(() => dispatch(stopFailed())); // the button comes back, to try again
}

/** Stops the answer being written. What was written so far stays in the chat. */
export const stopAnswer = createAsyncThunk<void, { workspaceId: string }>(
  "chat/stop",
  async ({ workspaceId }, { dispatch, getState }) => {
    const { running } = (getState() as { chat: ChatState }).chat;
    if (running) await sendStop(dispatch as Dispatch, workspaceId, running);
  },
);

export const askQuestion = createAsyncThunk<Thread, AskArg, { rejectValue: string }>(
  "chat/ask",
  async (
    { workspaceId, threadId, text, attachments = [], projectId, agentId, editId },
    { dispatch, getState, rejectWithValue },
  ) => {
    try {
      const body = {
        text,
        ...(threadId ? { threadId } : {}),
        ...(!threadId && projectId ? { projectId } : {}),
        ...(!threadId && agentId ? { agentId } : {}),
        ...(attachments.length ? { attachments } : {}),
        ...(editId ? { editId } : {}),
      };
      const thread = await streamAnswer(
        "/ask",
        body,
        workspaceHeaders(workspaceId),
        (live) => dispatch(liveUpdated(live)),
        started(dispatch, getState, workspaceId),
      );
      return finish(dispatch, workspaceId, thread);
    } catch (error) {
      // the old message may be gone already: show the chat as it really is
      if (editId && threadId) dispatch(chatApi.util.invalidateTags([{ type: "Thread", id: threadId }]));
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const confirmChange = createAsyncThunk<Thread, ConfirmArg, { rejectValue: string }>(
  "chat/confirm",
  async ({ workspaceId, threadId, pending = [] }, { dispatch, getState, rejectWithValue }) => {
    try {
      const path = `/threads/${encodeURIComponent(threadId)}/confirm`;
      // in an app's chat panel, the app's page makes its calls first, with the person's own session
      const calls = pending.filter((p) => p.browser);
      const results = Object.fromEntries(
        await Promise.all(
          calls.map(async (p) => [p.id, await callWithFiles(workspaceId, p.browser!)] as const),
        ),
      );
      const body = calls.length ? { results } : undefined;
      const thread = await streamAnswer(
        path,
        body,
        workspaceHeaders(workspaceId),
        (live) => dispatch(liveUpdated(live)),
        started(dispatch, getState, workspaceId),
      );
      return finish(dispatch, workspaceId, thread);
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const chatSlice = createSlice({
  name: "chat",
  initialState,
  reducers: {
    liveUpdated(state, action: { payload: Live }) {
      state.live = action.payload;
    },
    answerStarted(state, action: { payload: string }) {
      state.running = action.payload;
    },
    stopFailed(state) {
      state.stopping = false;
    },
    errorDismissed(state) {
      state.status = "idle";
      state.error = null;
    },
    openedHandled(state) {
      state.opened = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(stopAnswer.pending, (state) => {
        state.stopping = state.status === "answering";
      })
      .addCase(askQuestion.pending, (state, { meta }) => {
        Object.assign(state, initialState, {
          status: "answering",
          threadId: meta.arg.threadId,
          question: meta.arg.text,
          questionFiles: meta.arg.attachments ?? [],
          editId: meta.arg.editId ?? null,
        });
      })
      .addCase(confirmChange.pending, (state, { meta }) => {
        Object.assign(state, initialState, { status: "answering", threadId: meta.arg.threadId });
      })
      .addCase(askQuestion.fulfilled, (_state, { meta, payload }) => ({
        ...initialState,
        opened: meta.arg.threadId ? null : payload.id,
      }))
      .addCase(confirmChange.fulfilled, () => initialState)
      .addCase(askQuestion.rejected, (state, { payload }) => {
        state.status = "failed";
        state.error = payload ?? "Something went wrong. Please try again.";
      })
      .addCase(confirmChange.rejected, (state, { payload }) => {
        state.status = "failed";
        state.error = payload ?? "Something went wrong. Please try again.";
      });
  },
  selectors: {
    selectStopping: (s) => s.stopping,
    selectAnswering: (s) => s.status === "answering",
    selectChat: (s) => s,
  },
});

export const { liveUpdated, answerStarted, stopFailed, errorDismissed, openedHandled } = chatSlice.actions;
export const { selectStopping, selectAnswering, selectChat } = chatSlice.selectors;
