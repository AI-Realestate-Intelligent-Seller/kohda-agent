import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ListFilter } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type AnalyticsArgs,
  type AnalyticsSort,
  type AnalyticsTask,
  useCodingAnalyticsQuery,
} from "@/features/analytics/analyticsApi";
import { StatusBadge } from "@/features/coding/CodingDesk";
import type { CodingStatus } from "@/features/coding/codingApi";
import { formatCost, formatDuration, projectName } from "@/features/projects/format";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";
import { shortDate } from "@/lib/format";

const SIZE = 25;

const COLUMNS: { sort: AnalyticsSort; label: string; right?: boolean }[] = [
  { sort: "number", label: "#" },
  { sort: "title", label: "Title" },
  { sort: "project", label: "Project" },
  { sort: "status", label: "Status" },
  { sort: "created", label: "Created" },
  { sort: "time", label: "Time taken", right: true },
  { sort: "cost", label: "Cost", right: true },
];

const STATUS_NAMES: Record<CodingStatus, string> = {
  planning: "writing a plan",
  plan_ready: "plan ready",
  building: "building",
  ready: "ready to review",
  merged: "merged",
  rejected: "rejected",
  failed: "failed",
  cancelled: "cancelled",
};

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border bg-card p-4 shadow-sm">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
    </div>
  );
}

/** What coding tasks cost and how long they took, across the workspace's projects. For its owners and admins. */
export function AnalyticsPage() {
  const workspace = useCurrentWorkspace();
  const manager = workspace.role === "owner" || workspace.role === "admin";
  return (
    <div className="relative h-full overflow-y-auto">
      <div className="mx-auto max-w-6xl space-y-6 px-4 py-10">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Analytics</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            What your coding tasks cost and how long they took, across all your projects.
          </p>
        </div>
        {manager ? (
          <CodingAnalytics workspaceId={workspace.id} />
        ) : (
          <Alert>
            <AlertDescription>Only the workspace's owners and admins can see analytics.</AlertDescription>
          </Alert>
        )}
      </div>
    </div>
  );
}

function CodingAnalytics({ workspaceId }: { workspaceId: string }) {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<Omit<AnalyticsArgs, "workspaceId">>({
    sort: "created",
    order: "desc",
    page: 1,
    size: SIZE,
  });
  const [filtering, setFiltering] = useState(false); // everything shows at once; filters only when asked for
  const change = (more: Partial<AnalyticsArgs>) => setFilter((f) => ({ ...f, page: 1, ...more }));
  const { data, error, isLoading, isFetching, refetch } = useCodingAnalyticsQuery(
    { workspaceId, ...filter },
    { refetchOnMountOrArgChange: true },
  );
  const open = (t: AnalyticsTask) =>
    `/w/${workspaceId}/projects/${encodeURIComponent(t.projectId)}?task=${encodeURIComponent(t.id)}`;
  const sortBy = (sort: AnalyticsSort) =>
    change({
      sort,
      order:
        filter.sort === sort
          ? filter.order === "asc"
            ? "desc"
            : "asc"
          : sort === "title" || sort === "project"
            ? "asc"
            : "desc",
    });
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  const stats = data?.stats;
  const active = [filter.project, filter.since, filter.until].filter(Boolean).length;
  const filtered = active > 0;

  return (
    <>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            aria-expanded={filtering}
            aria-controls="analytics-filters"
            onClick={() => setFiltering(!filtering)}
          >
            <ListFilter className="size-4" aria-hidden /> Filters{active > 0 && ` (${active})`}
          </Button>
          {filtered && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => change({ project: undefined, since: undefined, until: undefined })}
            >
              Clear filters
            </Button>
          )}
        </div>
        {filtering && (
          <div id="analytics-filters" className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <Label htmlFor="analytics-project">Project</Label>
              <select
                id="analytics-project"
                className="h-9 rounded-md border bg-transparent px-2 text-sm"
                value={filter.project ?? ""}
                onChange={(e) => change({ project: e.target.value || undefined })}
              >
                <option value="">All projects</option>
                {data?.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {projectName(p.name)}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <Label htmlFor="analytics-since">From</Label>
              <Input
                id="analytics-since"
                type="date"
                className="w-40"
                value={filter.since ?? ""}
                onChange={(e) => change({ since: e.target.value || undefined })}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="analytics-until">To</Label>
              <Input
                id="analytics-until"
                type="date"
                className="w-40"
                value={filter.until ?? ""}
                onChange={(e) => change({ until: e.target.value || undefined })}
              />
            </div>
          </div>
        )}
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>
            <p>The analytics couldn't be loaded. {errorMessage(error)}</p>
            <Button variant="outline" size="sm" className="mt-2" disabled={isFetching} onClick={refetch}>
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {isLoading && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
          {[1, 2, 3, 4, 5].map((i) => (
            <Skeleton key={i} className="h-20 rounded-2xl" />
          ))}
        </div>
      )}

      {stats && (
        <section aria-label="Totals" className="space-y-2">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
            <Stat label="Tasks performed" value={String(stats.tasks)} />
            <Stat label="Total cost" value={formatCost(stats.costUsd)} />
            <Stat label="Total time spent" value={formatDuration(stats.seconds)} />
            <Stat label="Average cost per task" value={formatCost(stats.avgCostUsd)} />
            <Stat label="Average time per task" value={formatDuration(stats.avgSeconds)} />
          </div>
          {stats.tasks > 0 && (
            <p className="text-xs text-muted-foreground">
              {Object.entries(stats.byStatus)
                .map(([status, n]) => `${n} ${STATUS_NAMES[status as CodingStatus] ?? status}`)
                .join(" · ")}
            </p>
          )}
        </section>
      )}

      {data && (
        <section aria-label="Coding tasks" className="space-y-3">
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-sm">
              <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
                <tr>
                  {COLUMNS.map((c) => (
                    <th
                      key={c.sort}
                      scope="col"
                      aria-sort={
                        filter.sort === c.sort
                          ? filter.order === "asc"
                            ? "ascending"
                            : "descending"
                          : undefined
                      }
                      className={c.right ? "px-3 py-2 text-right" : "px-3 py-2"}
                    >
                      <button
                        type="button"
                        className="inline-flex items-center gap-1 font-medium hover:text-foreground"
                        onClick={() => sortBy(c.sort)}
                      >
                        {c.label}
                        {filter.sort === c.sort &&
                          (filter.order === "asc" ? (
                            <ArrowUp className="size-3" aria-hidden />
                          ) : (
                            <ArrowDown className="size-3" aria-hidden />
                          ))}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className={isFetching ? "opacity-60" : undefined}>
                {data.tasks.map((t) => (
                  <tr
                    key={t.id}
                    className="cursor-pointer border-t hover:bg-accent"
                    onClick={() => navigate(open(t))}
                  >
                    <td className="px-3 py-2 text-muted-foreground tabular-nums">#{t.number}</td>
                    <td className="max-w-xs truncate px-3 py-2">
                      <Link to={open(t)} className="hover:underline" onClick={(e) => e.stopPropagation()}>
                        {t.title}
                      </Link>
                    </td>
                    <td className="px-3 py-2">{projectName(t.projectName)}</td>
                    <td className="px-3 py-2">
                      <StatusBadge status={t.status} />
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">{shortDate(t.createdAt)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatDuration(t.timeSeconds)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{formatCost(t.costUsd)}</td>
                  </tr>
                ))}
                {data.tasks.length === 0 && (
                  <tr>
                    <td colSpan={COLUMNS.length} className="px-3 py-8 text-center text-muted-foreground">
                      {filtered
                        ? "No coding tasks match these filters."
                        : "No coding tasks yet. Start one on a project's page."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {data.total > 0 && (
            <div className="flex items-center justify-between gap-3 text-sm text-muted-foreground">
              <span>
                {(data.page - 1) * data.size + 1}–{Math.min(data.page * data.size, data.total)} of{" "}
                {data.total}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={data.page <= 1}
                  onClick={() => setFilter((f) => ({ ...f, page: f.page - 1 }))}
                >
                  <ChevronLeft className="size-4" /> Previous
                </Button>
                <span>
                  Page {data.page} of {pages}
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={data.page >= pages}
                  onClick={() => setFilter((f) => ({ ...f, page: f.page + 1 }))}
                >
                  Next <ChevronRight className="size-4" />
                </Button>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  );
}
