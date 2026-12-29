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
      { id: string; provider: Connection["provider"]; key: string; second?: string }
    >({
      query: ({ id, provider, key, second }) => ({
        url: `${ws(id)}/connections/${provider}`,
        method: "POST",
        body: { key, ...(second ? { second } : {}) },
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Connections", id }],
    }),
    /** An app's chat panel: where its sign-in popup goes (it carries a ticket: the popup has no session). */
    connectLink: build.mutation<{ url: string }, { id: string; provider: Connection["provider"] }>({
      query: ({ id, provider }) => ({ url: `${ws(id)}/connections/${provider}/link`, method: "POST" }),
    }),
    makeDefault: build.mutation<void, { id: string; provider: Connection["provider"]; account: string }>({
      query: ({ id, provider, account }) => ({
        url: `${ws(id)}/connections/${provider}/default`,
        method: "PUT",
        body: { account },
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Connections", id }],
    }),
    /** One account, or (no account) all of the app's. */
    disconnect: build.mutation<void, { id: string; provider: Connection["provider"]; account?: string }>({
      query: ({ id, provider, account }) => ({
        url: `${ws(id)}/connections/${provider}`,
        method: "DELETE",
        params: account ? { account } : undefined,
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Connections", id }],
    }),
  }),
});

export const {
  useConnectionsQuery,
  useConnectKeyMutation,
  useConnectLinkMutation,
  useMakeDefaultMutation,
  useDisconnectMutation,
} = connectionsApi;

/** Off to Connect (a Microsoft switch turned on): Kohda sends the browser on to the app's sign-in. */
export function openConnect(url: string): void {
  window.location.assign(url);
}

/** Where Connect goes: Kohda sends the browser to Google, Microsoft or GitHub, which brings it back to `back` in this app. */
export function connectUrl(provider: Connection["provider"], workspaceId: string, back: string): string {
  return `${config.apiUrl}/connections/${provider}/start?${new URLSearchParams({ workspace: workspaceId, next: back })}`;
}
