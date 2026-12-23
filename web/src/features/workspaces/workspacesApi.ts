import { baseApi } from "@/api/baseApi";
import type {
  InviteInfo,
  Invite,
  InviteResult,
  InviteRole,
  Member,
  Workspace,
  WorkspaceSettings,
} from "@/api/types";

const ws = (id: string) => `/workspaces/${encodeURIComponent(id)}`;

export const workspacesApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    workspaces: build.query<Workspace[], void>({
      query: () => "/workspaces",
      providesTags: (list) => [
        { type: "Workspace", id: "LIST" },
        ...(list ?? []).map((w) => ({ type: "Workspace" as const, id: w.id })),
      ],
    }),
    createWorkspace: build.mutation<Workspace, { name: string }>({
      query: (body) => ({ url: "/workspaces", method: "POST", body }),
      invalidatesTags: [{ type: "Workspace", id: "LIST" }, "Me"],
    }),
    renameWorkspace: build.mutation<Workspace, { id: string; name: string }>({
      query: ({ id, name }) => ({
        url: `/workspaces/${encodeURIComponent(id)}`,
        method: "PATCH",
        body: { name },
      }),
      invalidatesTags: (_r, _e, { id }) => [
        { type: "Workspace", id },
        { type: "Workspace", id: "LIST" },
        "Me",
      ],
    }),
    members: build.query<Member[], string>({
      query: (id) => `/workspaces/${encodeURIComponent(id)}/members`,
      providesTags: (_r, _e, id) => [{ type: "Members", id }],
    }),
    changeRole: build.mutation<Member[], { id: string; userId: string; role: InviteRole }>({
      query: ({ id, userId, role }) => ({
        url: `${ws(id)}/members/${encodeURIComponent(userId)}`,
        method: "PATCH",
        body: { role },
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Members", id }],
    }),
    /** Removing someone, or leaving (userId = yourself). */
    removeMember: build.mutation<void, { id: string; userId: string; leaving?: boolean }>({
      query: ({ id, userId }) => ({
        url: `${ws(id)}/members/${encodeURIComponent(userId)}`,
        method: "DELETE",
      }),
      invalidatesTags: (_r, _e, { id, leaving }) =>
        leaving ? ["Me", { type: "Workspace", id: "LIST" }] : [{ type: "Members", id }],
    }),
    invites: build.query<Invite[], string>({
      query: (id) => `${ws(id)}/invites`,
      providesTags: (_r, _e, id) => [{ type: "Invites", id }],
    }),
    invite: build.mutation<InviteResult, { id: string; email: string; role: InviteRole }>({
      query: ({ id, email, role }) => ({ url: `${ws(id)}/invites`, method: "POST", body: { email, role } }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Invites", id }],
    }),
    cancelInvite: build.mutation<void, { id: string; inviteId: string }>({
      query: ({ id, inviteId }) => ({
        url: `${ws(id)}/invites/${encodeURIComponent(inviteId)}`,
        method: "DELETE",
      }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Invites", id }],
    }),
    inviteInfo: build.query<InviteInfo, string>({
      query: (token) => `/invites/${encodeURIComponent(token)}`,
    }),
    acceptInvite: build.mutation<Workspace, string>({
      query: (token) => ({ url: `/invites/${encodeURIComponent(token)}/accept`, method: "POST" }),
      invalidatesTags: ["Me", { type: "Workspace", id: "LIST" }],
    }),
    workspaceSettings: build.query<WorkspaceSettings, string>({
      query: (id) => `${ws(id)}/settings`,
      providesTags: (_r, _e, id) => [{ type: "WorkspaceSettings", id }],
    }),
    saveWorkspaceSettings: build.mutation<WorkspaceSettings, { id: string; settings: WorkspaceSettings }>({
      query: ({ id, settings }) => ({ url: `${ws(id)}/settings`, method: "PUT", body: settings }),
      invalidatesTags: (_r, _e, { id }) => [
        { type: "WorkspaceSettings", id },
        { type: "Status", id },
        { type: "Voice", id },
      ],
    }),
  }),
});

export const {
  useWorkspacesQuery,
  useCreateWorkspaceMutation,
  useRenameWorkspaceMutation,
  useMembersQuery,
  useChangeRoleMutation,
  useRemoveMemberMutation,
  useInvitesQuery,
  useInviteMutation,
  useCancelInviteMutation,
  useInviteInfoQuery,
  useAcceptInviteMutation,
  useWorkspaceSettingsQuery,
  useSaveWorkspaceSettingsMutation,
} = workspacesApi;
