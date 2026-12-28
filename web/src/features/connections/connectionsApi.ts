import { baseApi } from "@/api/baseApi";
import type { Connection } from "@/api/types";
import { config } from "@/lib/config";

const ws = (id: string) => `/workspaces/${encodeURIComponent(id)}`;

export const connectionsApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    connections: build.query<Connection[], string>({
      query: (id) => `${ws(id)}/connections`,
      providesTags: (_r, _e, id) => [{ type: "Connections", id }],
    }),
    connectKey: build.mutation<
      { provider: string; account: string },
      { id: string; provider: Connection["provider"]; key: string }
    >({
      query: ({ id, provider, key }) => ({
        url: `${ws(id)}/connections/${provider}`,
        method: "POST",
        body: { key },
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Connections", id }],
    }),
    makeDefault: build.mutation<void, { id: string; provider: Connection["provider"]; account: string }>({
      query: ({ id, provider, account }) => ({
        url: `${ws(id)}/connections/${provider}/default`,
        method: "PUT",
        body: { account },
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Connections", id }],
    }),
    disconnect: build.mutation<void, { id: string; provider: Connection["provider"]; account: string }>({
      query: ({ id, provider, account }) => ({
        url: `${ws(id)}/connections/${provider}`,
        method: "DELETE",
        params: { account },
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Connections", id }],
    }),
  }),
});

export const { useConnectionsQuery, useConnectKeyMutation, useMakeDefaultMutation, useDisconnectMutation } =
  connectionsApi;

/** Where Connect goes: Kohda sends the browser to Google or GitHub, which brings it back to `back` in this app. */
export function connectUrl(provider: Connection["provider"], workspaceId: string, back: string): string {
  return `${config.apiUrl}/connections/${provider}/start?${new URLSearchParams({ workspace: workspaceId, next: back })}`;
}
