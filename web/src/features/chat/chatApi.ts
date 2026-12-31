import { baseApi, workspaceHeaders } from "@/api/baseApi";
import { apiErrorFrom } from "@/api/errors";
import type { BookmarkedAnswer, ChatStatus, Thread, ThreadSummary } from "@/api/types";
import { config } from "@/lib/config";
import { saveBlob } from "@/lib/save";

type InWorkspace = { workspaceId: string };
type ThreadArg = InWorkspace & { threadId: string };
export type ShareWho = "workspace" | "anyone";
type Share = { share: { url: string; who: ShareWho; updatedAt: string } | null };

const threadUrl = (id: string) => `/threads/${encodeURIComponent(id)}`;

export const chatApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    chatStatus: build.query<ChatStatus, InWorkspace>({
      query: ({ workspaceId }) => ({ url: "/status", headers: workspaceHeaders(workspaceId) }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Status", id: workspaceId }],
    }),
    threads: build.query<ThreadSummary[], InWorkspace & { archived?: boolean }>({
      query: ({ workspaceId, archived }) => ({
        url: "/threads",
        params: archived ? { archived } : undefined,
        headers: workspaceHeaders(workspaceId),
      }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Threads", id: workspaceId }],
    }),
    bookmarkedAnswers: build.query<BookmarkedAnswer[], InWorkspace>({
      query: ({ workspaceId }) => ({ url: "/threads/bookmarks", headers: workspaceHeaders(workspaceId) }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Threads", id: workspaceId }],
    }),
    /** Bookmark or archive a chat (or undo it). */
    keepThread: build.mutation<ThreadSummary, ThreadArg & { bookmarked?: boolean; archived?: boolean }>({
      query: ({ workspaceId, threadId, ...body }) => ({
        url: threadUrl(threadId),
        method: "PATCH",
        body,
        headers: workspaceHeaders(workspaceId),
      }),
      onQueryStarted: async ({ workspaceId, threadId }, { dispatch, queryFulfilled }) => {
        const done = await queryFulfilled.catch(() => null);
        if (done)
          dispatch(
            chatApi.util.updateQueryData("thread", { workspaceId, threadId }, (t) => {
              t.bookmarked = done.data.bookmarked;
              t.archived = done.data.archived;
            }),
          );
      },
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Threads", id: workspaceId }],
    }),
    /** Bookmark one answer: shown at once, taken back if Kohda refuses. */
    markAnswer: build.mutation<{ bookmarked: boolean }, ThreadArg & { messageId: string; on: boolean }>({
      query: ({ workspaceId, threadId, messageId, on }) => ({
        url: `${threadUrl(threadId)}/messages/${encodeURIComponent(messageId)}/bookmark`,
        method: "PUT",
        body: { on },
        headers: workspaceHeaders(workspaceId),
      }),
      onQueryStarted: async ({ workspaceId, threadId, messageId, on }, { dispatch, queryFulfilled }) => {
        const shown = dispatch(
          chatApi.util.updateQueryData("thread", { workspaceId, threadId }, (t) => {
            for (const m of t.messages) if (m.role === "assistant" && m.id === messageId) m.bookmarked = on;
          }),
        );
        await queryFulfilled.catch(() => shown.undo());
      },
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Threads", id: workspaceId }],
    }),
    chatShare: build.query<Share, ThreadArg>({
      query: ({ workspaceId, threadId }) => ({
        url: `${threadUrl(threadId)}/share`,
        headers: workspaceHeaders(workspaceId),
      }),
      keepUnusedDataFor: 0,
      providesTags: (_r, _e, { threadId }) => [{ type: "Share", id: threadId }],
    }),
    shareChat: build.mutation<Share, ThreadArg & { who: ShareWho }>({
      query: ({ workspaceId, threadId, who }) => ({
        url: `${threadUrl(threadId)}/share`,
        method: "PUT",
        body: { who },
        headers: workspaceHeaders(workspaceId),
      }),
      invalidatesTags: (_r, _e, { threadId }) => [{ type: "Share", id: threadId }],
    }),
    unshareChat: build.mutation<Share, ThreadArg>({
      query: ({ workspaceId, threadId }) => ({
        url: `${threadUrl(threadId)}/share`,
        method: "DELETE",
        headers: workspaceHeaders(workspaceId),
      }),
      invalidatesTags: (_r, _e, { threadId }) => [{ type: "Share", id: threadId }],
    }),
    thread: build.query<Thread, ThreadArg>({
      query: ({ workspaceId, threadId }) => ({
        url: threadUrl(threadId),
        headers: workspaceHeaders(workspaceId),
      }),
      providesTags: (_r, _e, { threadId }) => [{ type: "Thread", id: threadId }],
    }),
    deleteThread: build.mutation<void, ThreadArg>({
      query: ({ workspaceId, threadId }) => ({
        url: threadUrl(threadId),
        method: "DELETE",
        headers: workspaceHeaders(workspaceId),
      }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Threads", id: workspaceId }],
    }),
    /** Stops the answer being written; its stream then ends as usual. */
    stopAnswer: build.mutation<{ stopping: boolean }, ThreadArg>({
      query: ({ workspaceId, threadId }) => ({
        url: `${threadUrl(threadId)}/stop`,
        method: "POST",
        headers: workspaceHeaders(workspaceId),
      }),
    }),
    cancelChange: build.mutation<Thread, ThreadArg>({
      query: ({ workspaceId, threadId }) => ({
        url: `${threadUrl(threadId)}/cancel`,
        method: "POST",
        headers: workspaceHeaders(workspaceId),
      }),
      onQueryStarted: async ({ workspaceId, threadId }, { dispatch, queryFulfilled }) => {
        const { data } = await queryFulfilled;
        dispatch(chatApi.util.upsertQueryData("thread", { workspaceId, threadId }, data));
      },
    }),
  }),
});

export const {
  useChatStatusQuery,
  useThreadsQuery,
  useBookmarkedAnswersQuery,
  useKeepThreadMutation,
  useMarkAnswerMutation,
  useChatShareQuery,
  useShareChatMutation,
  useUnshareChatMutation,
  useThreadQuery,
  useDeleteThreadMutation,
  useCancelChangeMutation,
} = chatApi;

/** Saves the chat as a ZIP: chat.txt and a folder with its files. */
export async function downloadChat(workspaceId: string, chat: { id: string; title: string }) {
  const res = await fetch(`${config.apiUrl}${threadUrl(chat.id)}/download`, {
    credentials: "include",
    headers: workspaceHeaders(workspaceId),
  });
  if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null));
  saveBlob(await res.blob(), `${chat.title.slice(0, 60).trim() || "Chat"}.zip`);
}
