import { ExternalLink, GitPullRequest, Loader2, Plus } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { CollapsibleCard } from "@/components/common/CollapsibleCard";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  type CodingStatus,
  isWorking,
  useCodingTaskQuery,
  useCodingTasksQuery,
  useStartCodingTaskMutation,
} from "@/features/coding/codingApi";
import { CodingStatsBar, PhaseBreakdown } from "@/features/coding/CostBreakdown";
import { PreviewLink, TaskActions } from "@/features/coding/TaskActions";
import { formatCost, formatDuration } from "@/features/projects/format";
import { useGithubBranchesQuery } from "@/features/projects/projectsApi";

const LABELS: Record<CodingStatus, string> = {
  planning: "Writing a plan",
  plan_ready: "Plan ready",
  building: "Building",
  ready: "Ready to review",
  merged: "Merged",
  rejected: "Rejected",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function StatusBadge({ status }: { status: CodingStatus }) {
  const variant =
    status === "failed"
      ? "destructive"
      : status === "ready" || status === "plan_ready"
        ? "default"
        : "secondary";
  return <Badge variant={variant}>{LABELS[status]}</Badge>;
}

type Props = { workspaceId: string; projectId: string; canManage: boolean };
type DeskProps = Props & { repo: string; branch: string };

/** The project's coding desk: tasks, and the open one with its plan, progress and pull request. */
export function CodingDesk({ workspaceId, projectId, canManage, repo, branch }: DeskProps) {
  const list = useCodingTasksQuery({ workspaceId, projectId });
  const tasks = list.data?.tasks;
  const [params] = useSearchParams();
  const [openId, setOpenId] = useState<string | null>(params.get("task"));
  const [adding, setAdding] = useState(false);

  const waiting = tasks?.filter((t) => t.status === "plan_ready" || t.status === "ready").length ?? 0;
  const working = tasks?.filter(isWorking).length ?? 0;
  return (
    <CollapsibleCard
      title="Coding desk"
      defaultOpen={!!params.get("task")}
      hint={
        waiting ? (
          <Badge>{waiting} waiting for you</Badge>
        ) : working ? (
          `${working} in progress`
        ) : tasks?.length ? (
          `${tasks.length} task${tasks.length === 1 ? "" : "s"}`
        ) : (
          "Change this app's code"
        )
      }
    >
      <div className="space-y-3">
        {!!list.data?.stats.tasks && <CodingStatsBar stats={list.data.stats} />}
        {canManage && !adding && (
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            <Plus className="size-4" /> New task
          </Button>
        )}
        {adding && (
          <NewTask
            workspaceId={workspaceId}
            projectId={projectId}
            repo={repo}
            branch={branch}
            onDone={(id) => {
              setAdding(false);
              if (id) setOpenId(id);
            }}
          />
        )}
        {list.error && (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(list.error)}</AlertDescription>
          </Alert>
        )}
        {tasks?.length === 0 && !adding && (
          <p className="text-sm text-muted-foreground">
            Ask for a change to this project. Kohda writes a plan first, builds it after you say so, and opens
            a pull request. Approve merges it.
          </p>
        )}
        <ul className="divide-y rounded-md border">
          {tasks?.map((t) => (
            <li key={t.id}>
              <button
                type="button"
                className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-accent"
                onClick={() => setOpenId(openId === t.id ? null : t.id)}
              >
                <span className="truncate">
                  #{t.number} {t.title}
                </span>
                <span className="flex shrink-0 items-center gap-3">
                  <span className="text-xs text-muted-foreground tabular-nums">
                    {formatDuration(t.timeSeconds)} · {formatCost(t.costUsd)}
                  </span>
                  <StatusBadge status={t.status} />
                </span>
              </button>
              {openId === t.id && (
                <TaskView
                  workspaceId={workspaceId}
                  projectId={projectId}
                  taskId={t.id}
                  canManage={canManage}
                />
              )}
            </li>
          ))}
        </ul>
      </div>
    </CollapsibleCard>
  );
}

function NewTask({
  workspaceId,
  projectId,
  repo,
  branch,
  onDone,
}: {
  workspaceId: string;
  projectId: string;
  repo: string;
  branch: string;
  onDone: (id?: string) => void;
}) {
  const [title, setTitle] = useState("");
  const [details, setDetails] = useState("");
  const [baseBranch, setBaseBranch] = useState(branch);
  const branches = useGithubBranchesQuery({ workspaceId, repo });
  const [start, state] = useStartCodingTaskMutation();
  const submit = async () => {
    try {
      const task = await start({ workspaceId, projectId, title, details, baseBranch }).unwrap();
      onDone(task.id);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <div className="space-y-2 rounded-md border p-3">
      <Label htmlFor="coding-title">What should change?</Label>
      <Input
        id="coding-title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="Add due-date reminders"
      />
      <Label htmlFor="coding-details">Details (optional)</Label>
      <Textarea
        id="coding-details"
        value={details}
        onChange={(e) => setDetails(e.target.value)}
        placeholder="Who it's for, how it should work, what done looks like"
        rows={4}
      />
      <Label htmlFor="coding-branch">Merge into</Label>
      <select
        id="coding-branch"
        className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
        value={baseBranch}
        onChange={(e) => setBaseBranch(e.target.value)}
      >
        {[branch, ...(branches.data?.branches ?? []).filter((b) => b !== branch)].map((b) => (
          <option key={b} value={b}>
            {b}
          </option>
        ))}
      </select>
      <div className="flex gap-2">
        <Button size="sm" disabled={title.trim().length < 3 || state.isLoading} onClick={submit}>
          {state.isLoading && <Loader2 className="size-4 animate-spin" />} Write a plan
        </Button>
        <Button size="sm" variant="ghost" onClick={() => onDone()}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function TaskView({ workspaceId, projectId, taskId, canManage }: Props & { taskId: string }) {
  const args = { workspaceId, projectId, taskId };
  const task = useCodingTaskQuery(args);
  // while the AI works, a second subscription polls the task (reading it also syncs it with the AI)
  useCodingTaskQuery(args, { pollingInterval: 3000, skip: !isWorking(task.data) });
  if (task.isLoading) return <p className="px-3 pb-3 text-sm text-muted-foreground">Loading…</p>;
  if (task.error || !task.data)
    return <p className="px-3 pb-3 text-sm text-destructive">{errorMessage(task.error)}</p>;
  const t = task.data;
  return (
    <div className="space-y-3 px-3 pb-3 text-sm">
      {t.details && <p className="whitespace-pre-wrap text-muted-foreground">{t.details}</p>}
      {t.error && (
        <Alert variant="destructive">
          <AlertDescription>{t.error}</AlertDescription>
        </Alert>
      )}
      {t.plan && (
        <section>
          <h4 className="mb-1 font-medium">The plan</h4>
          <pre className="rounded-md bg-muted p-3 font-sans whitespace-pre-wrap">{t.plan}</pre>
        </section>
      )}
      {t.summary && (
        <section>
          <h4 className="mb-1 font-medium">What changed</h4>
          <pre className="rounded-md bg-muted p-3 font-sans whitespace-pre-wrap">{t.summary}</pre>
          {!!t.files?.length && (
            <ul className="mt-2 space-y-0.5 font-mono text-xs text-muted-foreground">
              {t.files.map((f) => (
                <li key={f.path}>
                  {f.status} {f.path}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {(t.repos ?? [])
        .filter((x) => x.prUrl)
        .map((x) => (
          <p key={x.repo} className="flex flex-wrap items-center gap-2">
            <a
              className="inline-flex items-center gap-1 underline"
              href={x.prUrl}
              target="_blank"
              rel="noreferrer"
            >
              <GitPullRequest className="size-4" /> {x.repo} #{x.prNumber} <ExternalLink className="size-3" />
            </a>
            {x.mergedSha && <span className="text-muted-foreground">merged</span>}
          </p>
        ))}
      {t.prUrl && (
        <p className="flex flex-wrap items-center gap-2">
          <a
            className="inline-flex items-center gap-1 underline"
            href={t.prUrl}
            target="_blank"
            rel="noreferrer"
          >
            <GitPullRequest className="size-4" /> Pull request #{t.prNumber}{" "}
            <ExternalLink className="size-3" />
          </a>
          {t.checks && t.checks.state !== "none" && (
            <span className="text-muted-foreground">
              Checks: {t.checks.state}
              {t.checks.note ? ` (${t.checks.note})` : ""}
            </span>
          )}
        </p>
      )}
      {t.database && <p className="text-muted-foreground">{t.database}</p>}
      {!!t.log?.length && (
        <details open={isWorking(t)}>
          <summary className="cursor-pointer text-muted-foreground">
            {isWorking(t) && <Loader2 className="mr-1 inline size-3 animate-spin" />}
            Progress ({t.log.length})
          </summary>
          <ul className="mt-1 max-h-60 space-y-0.5 overflow-auto text-xs text-muted-foreground">
            {t.log.map((l, i) => (
              <li key={`${l.at}-${i}`}>{l.text}</li>
            ))}
          </ul>
        </details>
      )}
      <section>
        <h4 className="mb-1 font-medium">Cost and time</h4>
        <PhaseBreakdown task={t} />
      </section>
      <p className="text-xs text-muted-foreground">
        Branch {t.branch} → {t.baseBranch}
      </p>
      <PreviewLink task={t} args={args} />
      {canManage && <TaskActions task={t} args={args} />}
    </div>
  );
}
