import { baseApi } from "@/api/baseApi";
import type { CodingStats, CodingStatus } from "@/features/coding/codingApi";

export type AnalyticsTask = {
  id: string;
  projectId: string;
  projectName: string;
  number: number;
  title: string;
  status: CodingStatus;
  createdAt: string;
  /** null: an older task that recorded nothing (shown as "—"). */
  timeSeconds: number | null;
  totalSeconds: number | null;
  costUsd: number | null;
};

export type AnalyticsSort = "number" | "title" | "project" | "status" | "created" | "time" | "cost";

export type CodingAnalytics = {
  stats: CodingStats;
  projects: { id: string; name: string }[];
  tasks: AnalyticsTask[];
  total: number;
  page: number;
  size: number;
};

export type AnalyticsArgs = {
  workspaceId: string;
  project?: string;
  /** YYYY-MM-DD, both ends included. */
  since?: string;
  until?: string;
  sort: AnalyticsSort;
  order: "asc" | "desc";
  page: number;
  size: number;
};

/** The workspace's coding tasks across its projects: totals and one page of the tasks (owners and admins). */
export const analyticsApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    codingAnalytics: build.query<CodingAnalytics, AnalyticsArgs>({
      query: ({ workspaceId, ...rest }) => ({
        url: `/workspaces/${encodeURIComponent(workspaceId)}/analytics/coding`,
        params: Object.fromEntries(Object.entries(rest).filter(([, v]) => v !== undefined && v !== "")),
      }),
      keepUnusedDataFor: 0,
    }),
  }),
});

export const { useCodingAnalyticsQuery } = analyticsApi;
