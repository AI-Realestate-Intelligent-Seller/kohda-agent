import { baseApi } from "@/api/baseApi";

/** An install task that is still going. */
export const OPEN = ["planning", "plan_ready", "building", "ready"];

export type PanelAction = {
  key: string;
  method: string;
  path: string;
  summary: string;
  change: boolean;
  learnedRoles: string[];
  on: boolean;
  blocked: boolean;
  roles: Record<string, boolean>;
};

export type PanelSettings = {
  enabled: boolean;
  /** Everyone signed in to the app may use Kohda there; off: only this workspace's members with an account in it. */
  openToUsers: boolean;
  publicId: string;
  origins: string[];
  apiBase: string;
  roles: string[];
  roleSwitches: Record<string, Record<string, boolean>>;
  hasSecret: boolean;
  approved: boolean;
  actions: PanelAction[];
  kohdaUrl: string;
  scriptTag: string;
  usage: { day: string; people: number; chats: number; messages: number; actions: number }[];
  install: { taskId: string; number: number; status: string; prUrl: string | null } | null;
  /** Kohda added the chat button, but the branch the project is on now doesn't have it. */
  missing?: boolean;
  appPath: string;
  waitingOrigins: string[];
  /** Merged, but the app's server still runs the older code: what Kohda found there. */
  notLive?: string;
  /** A hosted sign-in service the panel trusts (Clerk, Auth0, Supabase, Firebase). */
  signIn: { provider: string; issuer: string } | null;
};

export type PanelSave = Pick<PanelSettings, "enabled" | "origins" | "apiBase" | "roles" | "roleSwitches"> & {
  dismiss?: string[];
  resetSignIn?: boolean;
  openToUsers?: boolean;
};

type InProject = { workspaceId: string; projectId: string };
const url = ({ workspaceId, projectId }: InProject) =>
  `/workspaces/${encodeURIComponent(workspaceId)}/projects/${encodeURIComponent(projectId)}/panel`;

/** The chat panel inside an onboarded app (Phase 5): its settings, signing secret and usage. */
export const panelApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    panel: build.query<PanelSettings, InProject>({
      query: (a) => url(a),
      providesTags: (_r, _e, a) => [{ type: "Panel", id: a.projectId }],
    }),
    savePanel: build.mutation<PanelSettings, InProject & { body: PanelSave }>({
      query: ({ body, ...a }) => ({ url: url(a), method: "PUT", body }),
      invalidatesTags: (_r, _e, a) => [{ type: "Panel", id: a.projectId }],
    }),
    installPanel: build.mutation<
      { task: { id: string; number: number }; panel: PanelSettings },
      InProject & { data: boolean }
    >({
      query: ({ data, ...a }) => ({ url: `${url(a)}/install`, method: "POST", body: { data } }),
      invalidatesTags: (_r, _e, a) => [
        { type: "Panel", id: a.projectId },
        { type: "CodingTasks", id: a.projectId },
        { type: "Database", id: a.projectId },
      ],
    }),
    newPanelSecret: build.mutation<{ secret: string }, InProject>({
      query: (a) => ({ url: `${url(a)}/secret`, method: "POST" }),
      invalidatesTags: (_r, _e, a) => [{ type: "Panel", id: a.projectId }],
    }),
  }),
});

export const { usePanelQuery, useSavePanelMutation, useNewPanelSecretMutation, useInstallPanelMutation } =
  panelApi;
