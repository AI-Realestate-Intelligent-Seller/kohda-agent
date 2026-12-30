import { ExternalLink } from "lucide-react";

import type { Connection } from "@/api/types";
import { cn } from "@/lib/utils";

/**
 * Under a connected GitHub: GitHub's own page for this Kohda, which lists the person's organizations with Grant (an
 * owner) or Request (a member). GitHub shows that list by itself only the first time someone connects.
 */
export function OrgAccess({ app, className }: { app: Connection | undefined; className?: string }) {
  if (!app?.account || !app.orgAccess) return null;
  return (
    <p className={cn("text-xs text-muted-foreground", className)}>
      Need an organization's repositories?{" "}
      <a
        href={app.orgAccess}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1 font-medium text-primary underline underline-offset-2"
      >
        Choose organizations on GitHub
        <ExternalLink className="size-3" aria-hidden />
      </a>{" "}
      Sign in there as {app.account}. Owners press Grant. Members press Request, then an owner approves it.
    </p>
  );
}
