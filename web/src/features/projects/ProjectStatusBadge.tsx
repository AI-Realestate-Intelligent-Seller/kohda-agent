import { Badge } from "@/components/ui/badge";
import type { ProjectStatus } from "@/features/projects/types";
import { cn } from "@/lib/utils";

const LABELS: Record<ProjectStatus, string> = {
  onboarding: "Onboarding…",
  draft: "Draft – needs review",
  review: "Update to review",
  ready: "Ready",
  failed: "Didn't finish",
};

const STYLES: Record<ProjectStatus, string> = {
  onboarding: "bg-primary/10 text-primary",
  draft: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  review: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  ready: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  failed: "bg-destructive/10 text-destructive",
};

export function ProjectStatusBadge({ status, className }: { status: ProjectStatus; className?: string }) {
  return (
    <Badge variant="secondary" className={cn("font-medium", STYLES[status], className)}>
      {LABELS[status]}
    </Badge>
  );
}
