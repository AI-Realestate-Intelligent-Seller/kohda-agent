import type { CodingStats, CodingTask } from "@/features/coding/codingApi";
import { formatCost, formatDuration } from "@/features/projects/format";

/** The project's tasks in numbers: how many, how many merged, what they cost and how long they took. */
export function CodingStatsBar({ stats }: { stats: CodingStats }) {
  const items = [
    ["Tasks", String(stats.tasks)],
    ["Merged", String(stats.merged)],
    ["Total cost", formatCost(stats.costUsd)],
    ["Total time", formatDuration(stats.seconds)],
    ["Avg cost", formatCost(stats.avgCostUsd)],
    ["Avg time", formatDuration(stats.avgSeconds)],
  ];
  return (
    <dl
      aria-label="Coding totals"
      className="grid grid-cols-3 gap-px overflow-hidden rounded-md border bg-border text-sm sm:grid-cols-6"
    >
      {items.map(([label, value]) => (
        <div key={label} className="bg-background px-3 py-2">
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="font-medium tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const tokens = (n: number) => (n >= 1000 ? `${Math.round(n / 100) / 10}k` : String(n));

/** A task's cost and time, step by step (plan, new plan, build, changes), with the totals. */
export function PhaseBreakdown({ task }: { task: CodingTask }) {
  const phases = task.phases ?? [];
  return (
    <div className="space-y-1.5 text-xs">
      <p className="text-muted-foreground">
        Time taken <span className="font-medium text-foreground">{formatDuration(task.timeSeconds)}</span> ·
        start to finish{" "}
        <span className="font-medium text-foreground">{formatDuration(task.totalSeconds)}</span> · cost{" "}
        <span className="font-medium text-foreground">{formatCost(task.costUsd)}</span>
      </p>
      {phases.length > 0 && (
        <table className="w-full text-left tabular-nums">
          <thead className="text-muted-foreground">
            <tr>
              <th className="py-0.5 font-normal">Step</th>
              <th className="py-0.5 font-normal">Time</th>
              <th className="py-0.5 font-normal">Tokens in / out</th>
              <th className="py-0.5 text-right font-normal">Cost</th>
            </tr>
          </thead>
          <tbody>
            {phases.map((p, i) => (
              <tr key={`${p.kind}-${i}`} className="border-t">
                <td className="py-0.5" title={p.model ?? undefined}>
                  {p.label}
                  {!p.finishedAt && <span className="text-muted-foreground"> (running)</span>}
                </td>
                <td className="py-0.5">{formatDuration(p.seconds)}</td>
                <td
                  className="py-0.5"
                  title={`Cache reads ${p.cacheReadTokens}, cache writes ${p.cacheWriteTokens}`}
                >
                  {tokens(p.inputTokens + p.cacheReadTokens + p.cacheWriteTokens)} / {tokens(p.outputTokens)}
                </td>
                <td className="py-0.5 text-right">{formatCost(p.costUsd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
