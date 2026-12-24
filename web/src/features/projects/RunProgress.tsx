import { AlertCircle, Check, Circle, Loader2, Minus, X } from "lucide-react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import type { Run, RunStep } from "@/features/projects/types";
import { isActive } from "@/features/projects/types";
import { formatCost } from "@/features/projects/format";
import { cn } from "@/lib/utils";

const TITLES: Record<RunStep["name"], string> = {
  access: "Access",
  download: "Download",
  map: "Map",
  read: "Read",
  profile: "Profile",
  index: "Index",
};

function StepIcon({ state }: { state: RunStep["state"] }) {
  if (state === "done") return <Check className="size-4 text-emerald-600" aria-label="Done" />;
  if (state === "running")
    return <Loader2 className="size-4 animate-spin text-primary" aria-label="Running" />;
  if (state === "failed") return <X className="size-4 text-destructive" aria-label="Failed" />;
  if (state === "skipped") return <Minus className="size-4 text-muted-foreground" aria-label="Skipped" />;
  return <Circle className="size-3.5 text-muted-foreground/60" aria-label="Waiting" />;
}

const STATUS_TEXT: Partial<Record<Run["status"], string>> = {
  queued: "Waiting for another onboarding to finish…",
  cancelled: "Stopped.",
  interrupted: "Kohda restarted while this ran.",
};

type Props = { run: Run; canCancel?: boolean; cancelling?: boolean; onCancel?: () => void };

/** One onboarding run, step by step, live while it runs (the page polls). */
export function RunProgress({ run, canCancel, cancelling, onCancel }: Props) {
  const active = isActive(run);
  const review = run.status === "needs_review";
  return (
    <div className="space-y-3">
      <ol className="space-y-2.5" aria-label="Onboarding steps">
        {run.steps.map((step) => (
          <li key={step.name} className="flex items-start gap-3">
            <span className="mt-0.5 grid size-5 shrink-0 place-items-center">
              <StepIcon state={step.state} />
            </span>
            <div className="min-w-0">
              <p className={cn("text-sm font-medium", step.state === "pending" && "text-muted-foreground")}>
                {TITLES[step.name]}
              </p>
              {step.detail && step.state !== "pending" && (
                <p className="text-xs break-words text-muted-foreground">{step.detail}</p>
              )}
            </div>
          </li>
        ))}
        <li className="flex items-start gap-3">
          <span className="mt-0.5 grid size-5 shrink-0 place-items-center">
            {review ? (
              <Check className="size-4 text-emerald-600" />
            ) : (
              <Circle className="size-3.5 text-muted-foreground/60" />
            )}
          </span>
          <p className={cn("text-sm font-medium", !review && "text-muted-foreground")}>Review</p>
        </li>
      </ol>

      {run.error && (
        <Alert variant="destructive">
          <AlertCircle className="size-4" />
          <AlertDescription>{run.error}</AlertDescription>
        </Alert>
      )}
      {STATUS_TEXT[run.status] && !run.error && (
        <p className="text-sm text-muted-foreground">{STATUS_TEXT[run.status]}</p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-3 text-xs text-muted-foreground">
        <span>
          {active ? "Cost so far" : "Cost"} {formatCost(run.costUsd)}
          {run.modelCalls > 0 && ` · ${run.modelCalls} Claude call${run.modelCalls === 1 ? "" : "s"}`}
          {run.commitSha && ` · ${run.branch} @ ${run.commitSha.slice(0, 7)}`}
        </span>
        {active && canCancel && onCancel && (
          <Button size="sm" variant="outline" onClick={onCancel} disabled={cancelling}>
            {cancelling ? "Stopping…" : "Cancel"}
          </Button>
        )}
      </div>
    </div>
  );
}
