import { createApi, fetchBaseQuery } from "@reduxjs/toolkit/query/react";

import { config } from "@/lib/config";
import { panelAuth } from "@/lib/panel";

/** Requests made inside a workspace carry it in this header (the chat routes need it). */
export const WORKSPACE_HEADER = "X-Kohda-Workspace";

export const workspaceHeaders = (workspaceId: string) => ({
  [WORKSPACE_HEADER]: workspaceId,
  ...panelAuth(),
});

/**
 * The one RTK Query API. Features add their endpoints with `baseApi.injectEndpoints` (features/*\/…Api.ts), so each
 * feature owns its calls while sharing one cache, one set of tags and the session cookie (credentials: include).
 */
export const baseApi = createApi({
  reducerPath: "api",
  baseQuery: fetchBaseQuery({
    baseUrl: config.apiUrl,
    credentials: "include",
    // inside an app's chat panel (lib/panel.ts) there is no cookie: the panel session goes as a bearer token
    prepareHeaders: (headers) => {
      for (const [k, v] of Object.entries(panelAuth())) headers.set(k, v);
      return headers;
    },
  }),
  tagTypes: [
    "Slack",
    "Removal",
    "Me",
    "Workspace",
    "Members",
    "Invites",
    "WorkspaceSettings",
    "Threads",
    "Thread",
    "Share",
    "Status",
    "Files",
    "Voice",
    "Connections",
    "Agents",
    "Projects",
    "Project",
    "ProjectProfile",
    "GithubRepos",
    "CodingTasks",
    "CodingTask",
    "Panel",
    "Visitors",
    "Database",
  ],
  endpoints: () => ({}),
});
