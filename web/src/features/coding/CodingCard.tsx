import { Check, Circle, GitPullRequest, Loader2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { errorMessage } from "@/api/errors";
import { type CodingTask, isWorking, pollEvery, useCodingTaskQuery } from "@/features/coding/codingApi";
import { PhaseBreakdown } from "@/features/coding/CostBreakdown";
import { PreviewLink, TaskActions } from "@/features/coding/TaskActions";
import { cn } from "@/lib/utils";

type StepState = "done" | "now" | "next" | "stopped";

/** Plan → Build → Review → Merge, and where the task is. */
function stepsOf(t: CodingTask): { name: string; state: StepState }[] {
  const names = ["Plan", "Build", "Review", "Merge"];
  if (t.status === "merged") return names.map((name) => ({ name, state: "done" }));
  const ended = t.status === "failed" || t.status === "cancelled" || t.status === "rejected";
  const at =
    t.status === "planning" || t.status === "plan_ready"
      ? 0
      : t.status === "building"
        ? 1
        : t.status === "ready" || t.status === "rejected" || t.prUrl
          ? 2
          : t.plan
            ? 1
            : 0;
  return names.map((name, i) => ({
    name,
    state: i < at ? "done" : i > at ? "next" : ended ? "stopped" : t.status === "plan_ready" ? "done" : "now",
  }));
}

function headline(t: CodingTask): string {
  switch (t.status) {
    case "planning":
      return "Writing a plan…";
    case "plan_ready":
      return t.questions?.length
        ? "The plan is ready, with a question for you."
        : "The plan is ready. Build it?";
    case "building":
      return "Building it…";
    case "ready":
      return "Built. Look it over, then approve.";
    case "merged":
      return `Merged into ${t.baseBranch}. It shows once your host has deployed it.`;
    case "rejected":
      return "Rejected. Nothing changed in the app.";
    case "cancelled":
      return "Cancelled. Nothing changed in the app.";
    case "failed":
      return t.error ?? "It didn't work. Start a new task.";
  }
}

function Step({ name, state }: { name: string; state: StepState }) {
  return (
    <li
      aria-current={state === "now" ? "step" : undefined}
      className={cn(
        "flex items-center gap-1 text-xs",
        state === "next" ? "text-muted-foreground" : "font-medium",
        state === "stopped" && "text-destructive",
      )}
    >
      {state === "done" ? (
        <Check className="size-3.5 text-primary" aria-label="Done" />
      ) : state === "now" ? (
        <span className="mx-1 size-1.5 animate-pulse rounded-full bg-primary" aria-hidden />
      ) : state === "stopped" ? (
        <X className="size-3.5" aria-label="Stopped" />
      ) : (
        <Circle className="size-2.5" aria-hidden />
      )}
      {name}
    </li>
  );
}

function More({ title, open, children }: { title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details open={open} className="group">
      <summary className="cursor-pointer text-xs font-medium text-muted-foreground hover:text-foreground">
        {title}
      </summary>
      <div className="mt-1.5 max-h-64 overflow-y-auto rounded-md bg-muted p-3 whitespace-pre-wrap">
        {children}
      </div>
    </details>
  );
}

type Props = { workspaceId: string; projectId: string; number: number };

/** A coding task under the answer that started it, live: its steps, what the AI is doing, the plan, the preview and the
 * buttons to decide. The same in Kohda and in an app's own chat, so nobody has to go and look elsewhere. */
export function CodingCard({ workspaceId, projectId, number }: Props) {
  const args = { workspaceId, projectId, taskId: String(number) };
  const [every, setEvery] = useState(0);
  const task = useCodingTaskQuery(args, { pollingInterval: every });
  const t = task.data;
  const wanted = pollEvery(t);
  if (wanted !== every) setEvery(wanted); // reading the task also syncs it with the AI

  // The card grew (a plan, the finished work): bring its buttons into view, unless the person is reading elsewhere.
  const card = useRef<HTMLElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const stage = t?.status;
  const shown = useRef<string>(undefined);
  useEffect(() => {
    const box = card.current?.getBoundingClientRect();
    if (shown.current && shown.current !== stage && box && box.bottom > 0 && box.top < window.innerHeight)
      end.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    shown.current = stage;
  }, [stage]);

  if (!t)
    return (
      <p className="mt-3 rounded-xl border p-3 text-sm text-muted-foreground">
        {task.error ? errorMessage(task.error) : `Loading task #${number}…`}
      </p>
    );
  const last = t.log?.at(-1)?.text;
  const pulls = [
    ...(t.prUrl ? [{ url: t.prUrl, label: `Pull request #${t.prNumber}` }] : []),
    ...(t.repos ?? [])
      .filter((x) => x.prUrl)
      .map((x) => ({ url: x.prUrl!, label: `${x.repo} #${x.prNumber}` })),
  ];
  const files = [...(t.files ?? []), ...(t.repos ?? []).flatMap((x) => x.files ?? [])];
  return (
    <section
      ref={card}
      aria-label={`Coding task ${number}`}
      className="mt-3 space-y-3 rounded-xl border bg-background p-3.5 text-sm"
    >
      <div>
        <p className="font-medium">
          <span className="text-muted-foreground">#{t.number}</span> {t.title}
        </p>
        <ol className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
          {stepsOf(t).map((s) => (
            <Step key={s.name} {...s} />
          ))}
        </ol>
      </div>
      <div role="status">
        <p className={cn("flex items-center gap-2", t.status === "failed" && "text-destructive")}>
          {isWorking(t) && <Loader2 className="size-4 shrink-0 animate-spin text-primary" aria-hidden />}
          {headline(t)}
        </p>
        {isWorking(t) && last && <p className="mt-0.5 truncate pl-6 text-xs text-muted-foreground">{last}</p>}
      </div>
      {t.plan && t.status !== "planning" && (
        <More
          key={t.status === "plan_ready" ? "open" : "shut"}
          title="The plan"
          open={t.status === "plan_ready"}
        >
          {t.plan}
        </More>
      )}
      {t.summary && t.status !== "building" && (
        <More title="What changed" open={t.status === "ready"}>
          {t.summary}
          {!!files.length && (
            <span className="mt-2 block font-mono text-xs text-muted-foreground">
              {files.map((f) => `${f.status} ${f.path}`).join("\n")}
            </span>
          )}
        </More>
      )}
      {t.status === "ready" && (
        <div className="flex flex-wrap items-center gap-2">
          <PreviewLink task={t} args={args} />
          {t.checks && (t.checks.state === "waiting" || t.checks.state === "failed") && (
            <span className={t.checks.state === "failed" ? "text-destructive" : "text-muted-foreground"}>
              {t.checks.state === "failed"
                ? `Checks failed${t.checks.note ? `: ${t.checks.note}` : ""}`
                : "Checks are running…"}
            </span>
          )}
        </div>
      )}
      {t.database && <p className="text-muted-foreground">{t.database}</p>}
      {!!pulls.length && (
        <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
          {pulls.map((p) => (
            <a
              key={p.url}
              href={p.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 underline underline-offset-2 hover:text-foreground"
            >
              <GitPullRequest className="size-3.5" aria-hidden /> {p.label}
            </a>
          ))}
        </p>
      )}
      {(t.costUsd != null || t.timeSeconds != null) && (
        <details>
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground hover:text-foreground">
            Cost and time
          </summary>
          <div className="mt-1.5">
            <PhaseBreakdown task={t} />
          </div>
        </details>
      )}
      <div ref={end} className="scroll-mb-6">
        {t.canDecide && <TaskActions task={t} args={args} />}
      </div>
    </section>
  );
}
