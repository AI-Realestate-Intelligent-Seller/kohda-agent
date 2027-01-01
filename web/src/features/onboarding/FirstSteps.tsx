import { CheckCircle2, Circle, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import type { About, ConnectionApp, Workspace } from "@/api/types";
import { Button } from "@/components/ui/button";
import { ConnectAppsSheet } from "@/features/connections/ConnectApps";
import { useConnectionsQuery } from "@/features/connections/connectionsApi";
import { firstSteps, type Step } from "@/features/onboarding/questions";
import { useProjectsQuery } from "@/features/projects/projectsApi";
import { useMembersQuery } from "@/features/workspaces/workspacesApi";
import { storage } from "@/lib/storage";
import { cn } from "@/lib/utils";

type Props = {
  workspace: Workspace;
  about?: Partial<About>;
  onOnboardRepo: () => void;
  className?: string;
};

/** Home's "Your first steps", from the welcome answers. Ticks itself off; gone once done or closed. */
export function FirstSteps({ workspace, about, onOnboardRepo, className }: Props) {
  const key = `kohda.firstStepsClosed.${workspace.id}`;
  const [closed, setClosed] = useState(() => storage.get(key) === "1");
  const [app, setApp] = useState<ConnectionApp | null>(null); // the app whose Connect was pressed
  const answered = !!about && Object.keys(about).length > 0; // people from before the questions have none
  const manager = workspace.role === "owner" || workspace.role === "admin";
  const skip = closed || !answered;
  const connections = useConnectionsQuery(workspace.id, { skip });
  const projects = useProjectsQuery(workspace.id, { skip });
  const members = useMembersQuery(workspace.id, { skip: skip || !manager });
  if (skip || !connections.data || !projects.data) return null;

  const available = new Set<string>(
    connections.data.filter((c) => c.available !== false).map((c) => c.provider),
  );
  const steps = firstSteps(about, workspace.teamSize).filter((s) =>
    s.kind === "connect" ? available.has(s.app) : manager,
  );
  const done = (s: Step) =>
    s.kind === "connect"
      ? connections.data!.some((c) => c.provider === s.app && c.account)
      : s.kind === "repo"
        ? projects.data!.length > 0
        : (members.data?.length ?? 1) > 1;
  const left = steps.filter((s) => !done(s)).length;
  if (!left) return null;

  return (
    <section aria-label="Your first steps" className={cn("rounded-xl border bg-card p-4", className)}>
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">
          Your first steps{" "}
          <span className="font-normal text-muted-foreground">
            {steps.length - left} of {steps.length} done
          </span>
        </h2>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Hide first steps"
          onClick={() => {
            storage.set(key, "1");
            setClosed(true);
          }}
        >
          <X aria-hidden />
        </Button>
      </div>
      <ul className="mt-2 divide-y">
        {steps.map((s) => {
          const ok = done(s);
          return (
            <li key={s.title} className="flex items-center gap-3 py-3">
              {ok ? (
                <CheckCircle2 className="size-5 shrink-0 text-primary" aria-label="Done" />
              ) : (
                <Circle className="size-5 shrink-0 text-muted-foreground/50" aria-hidden />
              )}
              <div className="min-w-0 flex-1">
                <p className={cn("text-sm font-medium", ok && "text-muted-foreground line-through")}>
                  {s.title}
                </p>
                {!ok && <p className="text-xs leading-relaxed text-muted-foreground">{s.text}</p>}
              </div>
              {!ok &&
                (s.kind === "repo" ? (
                  <Button size="sm" variant="outline" onClick={onOnboardRepo}>
                    Add
                  </Button>
                ) : s.kind === "connect" ? (
                  <Button size="sm" variant="outline" aria-label={s.title} onClick={() => setApp(s.app)}>
                    Connect
                  </Button>
                ) : (
                  <Button asChild size="sm" variant="outline">
                    <Link to={`/w/${workspace.id}/settings`}>Invite</Link>
                  </Button>
                ))}
            </li>
          );
        })}
      </ul>
      <ConnectAppsSheet
        workspaceId={workspace.id}
        app={app ?? undefined}
        open={!!app}
        onOpenChange={(open) => !open && setApp(null)}
      />
    </section>
  );
}
