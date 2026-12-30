import { baseApi } from "@/api/baseApi";

export type AgentDraft = { name: string; useFor: string; instructions: string; tools: string[] };
export type Agent = AgentDraft & {
  id: string;
  shared: boolean;
  mine: boolean;
  creator: string;
  version: number;
  updatedAt: string;
  canEdit: boolean;
  canShare: boolean;
};
export type AgentList = {
  agents: Agent[];
  /** What an agent may be allowed, with the names people see. */
  tools: { id: string; label: string }[];
  /** `fromKohda`: one an app's admin has in their own Kohda workspace. */
  ready: (AgentDraft & { key: string; fromKohda?: boolean })[];
  /** In an app's chat panel only its admins make and change agents. */
  canManage?: boolean;
};
export type AgentVersion = AgentDraft & { version: number; savedBy: string; createdAt: string };

/** The server's limits (src/kohda/agents/models.py). */
export const LIMITS = { name: 60, useFor: 200, instructions: 8000 };

const base = (workspaceId: string) => `/workspaces/${encodeURIComponent(workspaceId)}/agents`;
const one = ({ workspaceId, agentId }: InAgent) => `${base(workspaceId)}/${encodeURIComponent(agentId)}`;
type InAgent = { workspaceId: string; agentId: string };

/** Agents: the page that manages them, and the chat box's picker. */
export const agentsApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    agents: build.query<AgentList, string>({
      query: base,
      providesTags: (_r, _e, id) => [{ type: "Agents", id }],
    }),
    agentVersions: build.query<AgentVersion[], InAgent>({
      query: (a) => `${one(a)}/versions`,
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
    createAgent: build.mutation<Agent, { workspaceId: string; draft: AgentDraft }>({
      query: ({ workspaceId, draft }) => ({ url: base(workspaceId), method: "POST", body: draft }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
    addReadyAgent: build.mutation<Agent, { workspaceId: string; key: string }>({
      query: ({ workspaceId, key }) => ({
        url: `${base(workspaceId)}/ready/${encodeURIComponent(key)}`,
        method: "POST",
      }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
    editAgent: build.mutation<Agent, InAgent & { draft: AgentDraft; version: number }>({
      query: ({ draft, version, ...a }) => ({ url: one(a), method: "PUT", body: { ...draft, version } }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
    restoreAgent: build.mutation<Agent, InAgent & { restore: number; version: number }>({
      query: ({ restore, version, ...a }) => ({
        url: `${one(a)}/versions/${restore}/restore`,
        method: "POST",
        body: { version },
      }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
    shareAgent: build.mutation<Agent, InAgent & { shared: boolean }>({
      query: ({ shared, ...a }) => ({ url: `${one(a)}/shared`, method: "PUT", body: { shared } }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
    deleteAgent: build.mutation<void, InAgent>({
      query: (a) => ({ url: one(a), method: "DELETE" }),
      invalidatesTags: (_r, _e, { workspaceId }) => [{ type: "Agents", id: workspaceId }],
    }),
  }),
});

export const {
  useAgentsQuery,
  useAgentVersionsQuery,
  useCreateAgentMutation,
  useAddReadyAgentMutation,
  useEditAgentMutation,
  useRestoreAgentMutation,
  useShareAgentMutation,
  useDeleteAgentMutation,
} = agentsApi;
