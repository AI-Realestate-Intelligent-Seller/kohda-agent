import { createAsyncThunk, createSlice } from "@reduxjs/toolkit";

import { workspaceHeaders } from "@/api/baseApi";
import { errorMessage } from "@/api/errors";
import { streamAnswer } from "@/api/sse";
import type { Attachment, Live, Thread } from "@/api/types";
import { chatApi } from "@/features/chat/chatApi";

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
};

const initialState: ChatState = {
  status: "idle",
  threadId: null,
  question: null,
  questionFiles: [],
  live: { text: "", steps: [] },
  error: null,
  opened: null,
};

export type AskArg = {
  workspaceId: string;
  threadId: string | null;
  text: string;
  attachments?: Attachment[];
};
type ConfirmArg = { workspaceId: string; threadId: string };

/** Both answer routes end the same way: the finished thread goes into the cache and the thread list is refreshed. */
function finish(dispatch: (a: unknown) => unknown, workspaceId: string, thread: Thread) {
  dispatch(chatApi.util.upsertQueryData("thread", { workspaceId, threadId: thread.id }, thread));
  dispatch(
    chatApi.util.invalidateTags([
      { type: "Threads", id: workspaceId },
      { type: "Status", id: workspaceId },
      { type: "Files", id: workspaceId }, // Kohda may have made files
    ]),
  );
  return thread;
}

export const askQuestion = createAsyncThunk<Thread, AskArg, { rejectValue: string }>(
  "chat/ask",
  async ({ workspaceId, threadId, text, attachments = [] }, { dispatch, rejectWithValue }) => {
    try {
      const body = {
        text,
        ...(threadId ? { threadId } : {}),
        ...(attachments.length ? { attachments } : {}),
      };
      const thread = await streamAnswer("/ask", body, workspaceHeaders(workspaceId), (live) =>
        dispatch(liveUpdated(live)),
      );
      return finish(dispatch, workspaceId, thread);
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const confirmChange = createAsyncThunk<Thread, ConfirmArg, { rejectValue: string }>(
  "chat/confirm",
  async ({ workspaceId, threadId }, { dispatch, rejectWithValue }) => {
    try {
      const path = `/threads/${encodeURIComponent(threadId)}/confirm`;
      const thread = await streamAnswer(path, undefined, workspaceHeaders(workspaceId), (live) =>
        dispatch(liveUpdated(live)),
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
      .addCase(askQuestion.pending, (state, { meta }) => {
        Object.assign(state, initialState, {
          status: "answering",
          threadId: meta.arg.threadId,
          question: meta.arg.text,
          questionFiles: meta.arg.attachments ?? [],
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
    selectAnswering: (s) => s.status === "answering",
    selectChat: (s) => s,
  },
});

export const { liveUpdated, errorDismissed, openedHandled } = chatSlice.actions;
export const { selectAnswering, selectChat } = chatSlice.selectors;
