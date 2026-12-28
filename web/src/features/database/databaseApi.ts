import { baseApi } from "@/api/baseApi";

export type HostedService = "supabase" | "firebase";
/** Sign in first (connect), or say which project (choices), or connected (database). */
export type HostedAnswer = Partial<ProjectDatabase> & {
  connect?: string;
  choices?: { id: string; name: string }[];
};

export type ProjectDatabase = {
  database: {
    host: string;
    port: number;
    name: string;
    user: string;
    allowChanges: boolean;
    updatedAt: string;
    /** PostgreSQL, MongoDB… */
    engine: string;
    /** Through the app's own server, with no connection string. */
    viaApp: boolean;
  } | null;
  /** Connecting through the app itself: how far it is. */
  auto: {
    state: "building" | "waiting" | "connected" | "off" | "failed";
    error: string;
    task: { id: string; number: number; status: string } | null;
  } | null;
  canAuto: boolean;
  /** For an app with no server of its own. used: onboarding saw it in the code. */
  services: { name: HostedService; available: boolean; used: boolean }[];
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
    connectThroughApp: build.mutation<ProjectDatabase, InProject & { address?: string }>({
      query: ({ address = "", ...a }) => ({ url: `${url(a)}/auto`, method: "POST", body: { address } }),
      invalidatesTags: (_r, _e, a) => [
        { type: "Database", id: a.projectId },
        { type: "CodingTasks", id: a.projectId },
      ],
    }),
    connectHosted: build.mutation<HostedAnswer, InProject & { service: HostedService; project?: string }>({
      query: ({ service, project = "", ...a }) => ({
        url: `${url(a)}/hosted`,
        method: "POST",
        body: { service, project },
      }),
      invalidatesTags: (_r, _e, a) => [{ type: "Database", id: a.projectId }],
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
  useConnectHostedMutation,
  useConnectThroughAppMutation,
  useAllowDatabaseChangesMutation,
  useDisconnectDatabaseMutation,
} = databaseApi;
