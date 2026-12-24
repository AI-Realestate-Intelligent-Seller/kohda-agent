import { baseApi } from "@/api/baseApi";
import type { SlackSetup } from "@/api/types";
import { config } from "@/lib/config";

const ws = (id: string) => `/workspaces/${encodeURIComponent(id)}`;

export const slackApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    slack: build.query<SlackSetup, string>({
      query: (id) => `${ws(id)}/slack`,
      providesTags: (_r, _e, id) => [{ type: "Slack", id }],
    }),
    welcomeAgain: build.mutation<{ sent: number }, { id: string; team: string }>({
      query: ({ id, team }) => ({
        url: `${ws(id)}/slack/${encodeURIComponent(team)}/welcome`,
        method: "POST",
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Slack", id }],
    }),
    removeSlack: build.mutation<void, { id: string; team: string }>({
      query: ({ id, team }) => ({ url: `${ws(id)}/slack/${encodeURIComponent(team)}`, method: "DELETE" }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Slack", id }],
    }),
  }),
});

export const { useSlackQuery, useWelcomeAgainMutation, useRemoveSlackMutation } = slackApi;

/** "Add to Slack": Kohda sends the browser to Slack, which brings it back to this workspace's Settings. */
export const addToSlackUrl = (workspaceId: string) =>
  `${config.apiUrl}/slack/install/start?${new URLSearchParams({ workspace: workspaceId })}`;
