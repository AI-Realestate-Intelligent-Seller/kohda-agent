import { baseApi } from "@/api/baseApi";

export type ProjectDatabase = {
  database: {
    host: string;
    port: number;
    name: string;
    user: string;
    allowChanges: boolean;
    updatedAt: string;
  } | null;
  /** The last changes Kohda made there, newest first. */
  changes: { by: string; summary: string; sql: string; rows: number; at: string }[];
  /** Right after connecting: how many tables the login can read. */
  tables?: number;
};

type InProject = { workspaceId: string; projectId: string };
const url = ({ workspaceId, projectId }: InProject) =>
  `/workspaces/${encodeURIComponent(workspaceId)}/projects/${encodeURIComponent(projectId)}/database`;

/** A project's own database: owners and admins only. The connection string goes in and never comes back. */
export const databaseApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    projectDatabase: build.query<ProjectDatabase, InProject>({
      query: (a) => url(a),
      providesTags: (_r, _e, a) => [{ type: "Database", id: a.projectId }],
    }),
    connectDatabase: build.mutation<ProjectDatabase, InProject & { secret: string; allowChanges: boolean }>({
      query: ({ secret, allowChanges, ...a }) => ({
        url: url(a),
        method: "PUT",
        body: { secret, allowChanges },
      }),
      invalidatesTags: (_r, _e, a) => [{ type: "Database", id: a.projectId }],
    }),
    allowDatabaseChanges: build.mutation<ProjectDatabase, InProject & { allowChanges: boolean }>({
      query: ({ allowChanges, ...a }) => ({ url: url(a), method: "PATCH", body: { allowChanges } }),
      invalidatesTags: (_r, _e, a) => [{ type: "Database", id: a.projectId }],
    }),
    disconnectDatabase: build.mutation<ProjectDatabase, InProject>({
      query: (a) => ({ url: url(a), method: "DELETE" }),
      invalidatesTags: (_r, _e, a) => [{ type: "Database", id: a.projectId }],
    }),
  }),
});

export const {
  useProjectDatabaseQuery,
  useConnectDatabaseMutation,
  useAllowDatabaseChangesMutation,
  useDisconnectDatabaseMutation,
} = databaseApi;
