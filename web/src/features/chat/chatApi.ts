import { baseApi, workspaceHeaders } from "@/api/baseApi";
import type { ChatStatus, Thread, ThreadSummary } from "@/api/types";

type InWorkspace = { workspaceId: string };
type ThreadArg = InWorkspace & { threadId: string };

const threadUrl = (id: string) => `/threads/${encodeURIComponent(id)}`;

export const chatApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    chatStatus: build.query<ChatStatus, InWorkspace>({
      query: ({ workspaceId }) => ({ url: "/status", headers: workspaceHeaders(workspaceId) }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Status", id: workspaceId }],
    }),
    threads: build.query<ThreadSummary[], InWorkspace>({
      query: ({ workspaceId }) => ({ url: "/threads", headers: workspaceHeaders(workspaceId) }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Threads", id: workspaceId }],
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
  useThreadQuery,
  useDeleteThreadMutation,
  useCancelChangeMutation,
} = chatApi;
