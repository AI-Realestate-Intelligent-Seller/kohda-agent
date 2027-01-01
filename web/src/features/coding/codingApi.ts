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
  /** The steps' costs added up; null for an older task that recorded none (shown as "—"). */
  costUsd: number | null;
  /** Time taken: the steps the AI ran, added up (seconds). null for an older task. */
  timeSeconds: number | null;
  /** From the task's start to its end (to now while it's open). null for an older task. */
  totalSeconds: number | null;
  /** What Anthropic reported for the whole session. */
  reportedCostUsd?: number;
  /** Each step the AI ran: plan, new plan, build, changes, solving a conflict. */
  phases?: CodingPhase[];
  finishedAt?: string | null;
  error: string | null;
  /** On one task: this person may build, approve, reject. */
  canDecide?: boolean;
  /** It takes the chatbot out of the code: merging it deletes the project from Kohda. */
  endsProject?: boolean;
  createdAt: string;
  updatedAt: string;
  checks?: { state: "none" | "waiting" | "passed" | "failed" | "unknown"; note?: string; url?: string };
  /** Kohda's own picture of the finished work. none: `note` says why, when the AI said so. */
  preview?: { state: "none" | "ready"; pages?: number; note?: string };
  /** What Approve does to the database, and after it what it did. */
  database?: string;
};

export type CodingPhase = {
  kind: "plan" | "replan" | "build" | "changes" | "conflicts";
  label: string;
  model: string | null;
  startedAt: string;
  finishedAt: string | null;
  seconds: number;
  inputTokens: number;
  outputTokens: number;
  cacheReadTokens: number;
  cacheWriteTokens: number;
  costUsd: number;
};

/** Totals over tasks. Averages are over the tasks that have data; null when none has. */
export type CodingStats = {
  tasks: number;
  merged: number;
  byStatus: Partial<Record<CodingStatus, number>>;
  costUsd: number | null;
  seconds: number | null;
  avgCostUsd: number | null;
  avgSeconds: number | null;
};

export const isWorking = (t?: CodingTask) => t?.status === "planning" || t?.status === "building";

/** How often to ask again: while the AI works, then until the checks have settled. 0: no more. */
export function pollEvery(t: CodingTask | undefined): number {
  if (isWorking(t)) return 3000;
  return t?.status === "ready" && t.checks?.state === "waiting" ? 10_000 : 0;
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
      codingTasks: build.query<{ tasks: CodingTask[]; stats: CodingStats }, InProject>({
        query: (a) => base(a),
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
      /** A link to the preview: no sign-in, for one hour. */
      previewCodingTask: build.mutation<{ url: string; expiresAt: string }, InTask>({
        query: (a) => ({ url: `${one(a)}/preview`, method: "POST" }),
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
  usePreviewCodingTaskMutation,
  useChangeCodingPlanMutation,
  useBuildCodingTaskMutation,
  useAskCodingChangesMutation,
  useApproveCodingTaskMutation,
  useRejectCodingTaskMutation,
  useCancelCodingTaskMutation,
} = codingApi;
