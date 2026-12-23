import { createApi, fetchBaseQuery } from "@reduxjs/toolkit/query/react";

import { config } from "@/lib/config";

/** Requests made inside a workspace carry it in this header (the chat routes need it). */
export const WORKSPACE_HEADER = "X-Kohda-Workspace";

export const workspaceHeaders = (workspaceId: string) => ({ [WORKSPACE_HEADER]: workspaceId });

/**
 * The one RTK Query API. Features add their endpoints with `baseApi.injectEndpoints` (features/*\/…Api.ts), so each
 * feature owns its calls while sharing one cache, one set of tags and the session cookie (credentials: include).
 */
export const baseApi = createApi({
  reducerPath: "api",
  baseQuery: fetchBaseQuery({ baseUrl: config.apiUrl, credentials: "include" }),
  tagTypes: [
    "Me",
    "Workspace",
    "Members",
    "Invites",
    "WorkspaceSettings",
    "Threads",
    "Thread",
    "Status",
    "Files",
    "Voice",
    "Connections",
  ],
  endpoints: () => ({}),
});
