import { baseApi } from "@/api/baseApi";

export type CodingStatus =
  "planning" | "plan_ready" | "building" | "ready" | "merged" | "rejected" | "failed" | "cancelled";

export type CodingTask = {
  id: string;
  projectId: string;
  number: number;
  title: string;
  details: string;
  status: CodingStatus;
  baseBranch: string;
  branch: string;
  plan?: string | null;
  /** What the plan leaves open, while it waits for a decision. */
  questions?: string[];
  summary?: string | null;
  files?: { path: string; status: string }[];
  log?: { at: string; text: string }[];
  headSha: string | null;
  prNumber: number | null;
  prUrl: string | null;
  mergedSha: string | null;
  /** The project's other repos: each changed one gets its own pull request. */
  repos?: {
    repo: string;
    baseBranch: string;
    prNumber?: number;
    prUrl?: string;
    mergedSha?: string;
    files?: { path: string; status: string }[];
  }[];
  costUsd: number;
  error: string | null;
  /** On one task: this person may build, approve, reject. */
  canDecide?: boolean;
  createdAt: string;
  updatedAt: string;
  checks?: { state: "none" | "waiting" | "passed" | "failed" | "unknown"; note?: string; url?: string };
  preview?: { state: "none" | "building" | "ready" | "failed" | "unknown"; url?: string; host?: string };
};

export const isWorking = (t?: CodingTask) => t?.status === "planning" || t?.status === "building";

const LATE = 3 * 60_000; // a host can take this long to tell GitHub about a new branch's preview

/** How often to ask again: while the AI works, then until the preview and the checks have settled. 0: no more. */
export function pollEvery(t: CodingTask | undefined, now = Date.now()): number {
  if (isWorking(t)) return 3000;
  if (t?.status !== "ready") return 0;
  return waitingForPreview(t, now) || t.checks?.state === "waiting" ? 10_000 : 0;
}

export function waitingForPreview(t: CodingTask, now = Date.now()): boolean {
  if (t.status !== "ready" || !t.preview) return false;
  return (
    t.preview.state === "building" ||
    (t.preview.state === "none" && now - new Date(t.updatedAt).getTime() < LATE)
  );
}

type InProject = { workspaceId: string; projectId: string };
type InTask = InProject & { taskId: string };
const base = ({ workspaceId, projectId }: InProject) =>
  `/workspaces/${encodeURIComponent(workspaceId)}/projects/${encodeURIComponent(projectId)}/coding`;
const one = (a: InTask) => `${base(a)}/${encodeURIComponent(a.taskId)}`;

/** The coding desk (Phase 4): plan → build → pull request → Approve, for an onboarded project. */
export const codingApi = baseApi.injectEndpoints({
  endpoints: (build) => {
    const action = (path: string) =>
      build.mutation<CodingTask, InTask & { body?: Record<string, unknown> }>({
        query: ({ body, ...a }) => ({ url: `${one(a)}/${path}`, method: "POST", body: body ?? {} }),
        invalidatesTags: (_r, _e, a) => [
          { type: "CodingTask", id: a.taskId },
          { type: "CodingTasks", id: a.projectId },
        ],
      });
    return {
      codingTasks: build.query<CodingTask[], InProject>({
        query: (a) => base(a),
        transformResponse: (r: { tasks: CodingTask[] }) => r.tasks,
        providesTags: (_r, _e, a) => [{ type: "CodingTasks", id: a.projectId }],
      }),
      codingTask: build.query<CodingTask, InTask>({
        query: (a) => one(a),
        keepUnusedDataFor: 0,
        providesTags: (_r, _e, a) => [{ type: "CodingTask", id: a.taskId }],
      }),
      startCodingTask: build.mutation<
        CodingTask,
        InProject & { title: string; details: string; baseBranch?: string }
      >({
        query: ({ title, details, baseBranch, ...a }) => ({
          url: base(a),
          method: "POST",
          body: { title, details, ...(baseBranch ? { baseBranch } : {}) },
        }),
        invalidatesTags: (_r, _e, a) => [{ type: "CodingTasks", id: a.projectId }],
      }),
      changeCodingPlan: action("plan"),
      buildCodingTask: action("build"),
      askCodingChanges: action("changes"),
      approveCodingTask: action("approve"),
      rejectCodingTask: action("reject"),
      cancelCodingTask: action("cancel"),
    };
  },
});

export const {
  useCodingTasksQuery,
  useCodingTaskQuery,
  useStartCodingTaskMutation,
  useChangeCodingPlanMutation,
  useBuildCodingTaskMutation,
  useAskCodingChangesMutation,
  useApproveCodingTaskMutation,
  useRejectCodingTaskMutation,
  useCancelCodingTaskMutation,
} = codingApi;
