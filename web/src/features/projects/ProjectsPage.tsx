import { AppWindow, ArrowUpRight, FolderGit2, GitBranch, Lock, Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useConnectedNotice } from "@/features/connections/useConnectedNotice";
import { projectName, projectSource } from "@/features/projects/format";
import { OnboardDialog } from "@/features/projects/OnboardDialog";
import { ProjectStatusBadge } from "@/features/projects/ProjectStatusBadge";
import { useProjectsQuery } from "@/features/projects/projectsApi";
import { isActive } from "@/features/projects/types";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

/** The workspace's projects: each onboarded repo and branch, with where onboarding stands. */
export function ProjectsPage() {
  const workspace = useCurrentWorkspace();
  const manager = workspace.role === "owner" || workspace.role === "admin";
  const [onboarding, setOnboarding] = useState(false);
  const projects = useProjectsQuery(workspace.id);
  // while something is onboarding, a second subscription polls the same list so statuses move on by themselves
  const busy = projects.data?.some((p) => isActive(p.latestRun)) ?? false;
  useProjectsQuery(workspace.id, { pollingInterval: 3000, skip: !busy });
  useConnectedNotice(workspace.id); // back from connecting GitHub

  return (
    <div className="relative h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-6 px-4 py-10">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Projects</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Repos and apps Kohda has learned. Ask about any of them in a chat.
            </p>
          </div>
          {manager && (
            <Button onClick={() => setOnboarding(true)}>
              <Plus className="size-4" />
              Onboard your agent
            </Button>
          )}
        </div>

        {projects.isLoading && (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,16rem),1fr))] gap-5">
            <Skeleton className="h-52 rounded-2xl" />
            <Skeleton className="h-52 rounded-2xl" />
          </div>
        )}
        {projects.error && (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(projects.error)}</AlertDescription>
          </Alert>
        )}

        {projects.data && projects.data.length === 0 && (
          <div className="flex flex-col items-center rounded-xl border border-dashed px-6 py-14 text-center">
            <FolderGit2 className="size-8 text-muted-foreground" aria-hidden />
            <p className="mt-3 font-medium">No projects yet</p>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">
              {manager
                ? "Pick one of your GitHub repos. Kohda reads it, tells you what it learned, and then answers questions about the code."
                : "An owner or admin of this workspace can onboard your agent."}
            </p>
            {manager && (
              <Button className="mt-5" onClick={() => setOnboarding(true)}>
                <Plus className="size-4" />
                Onboard your agent
              </Button>
            )}
          </div>
        )}

        {projects.data && projects.data.length > 0 && (
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,16rem),1fr))] gap-5">
            {projects.data.map((p) => (
              <li key={p.id} className="min-w-0">
                <Link
                  to={`/w/${workspace.id}/projects/${p.id}`}
                  title={projectSource(p)}
                  className="group relative isolate flex h-full flex-col rounded-2xl pt-8 transition-transform focus-visible:outline-2 focus-visible:outline-ring motion-safe:hover:-translate-y-1"
                >
                  <span
                    aria-hidden
                    className="absolute inset-x-0 top-3 bottom-0 -z-20 rounded-2xl rounded-tl-none bg-sky-300 dark:bg-sky-800"
                  >
                    <span className="absolute -top-3 left-0 h-6 w-2/5 rounded-tl-xl rounded-tr-2xl bg-inherit after:absolute after:right-0 after:bottom-0 after:h-full after:w-6 after:translate-x-1/3 after:skew-x-[35deg] after:rounded-tr-lg after:bg-inherit" />
                  </span>
                  <span
                    aria-hidden
                    className="absolute inset-x-3 top-6 -z-10 h-8 rounded-t-xl bg-white/80 shadow-sm transition-transform group-hover:-translate-y-1"
                  />
                  <span className="flex min-h-44 flex-1 flex-col rounded-2xl border border-sky-200/80 bg-linear-to-b from-sky-50 to-card p-5 shadow-sm transition-shadow group-hover:shadow-md dark:border-sky-900 dark:from-sky-950 dark:to-card">
                    <span className="flex items-center justify-between gap-2">
                      <ProjectStatusBadge status={p.status} />
                      <ArrowUpRight
                        className="size-4 text-muted-foreground group-hover:text-foreground"
                        aria-hidden
                      />
                    </span>
                    <span className="mt-4 flex items-center gap-2">
                      <span className="truncate text-lg font-semibold tracking-tight">
                        {projectName(p.name)}
                      </span>
                      {p.private && (
                        <Lock className="size-3.5 shrink-0 text-muted-foreground" aria-label="Private" />
                      )}
                    </span>
                    {p.summary && (
                      <span className="mt-1 line-clamp-2 text-sm text-muted-foreground">{p.summary}</span>
                    )}
                    <span className="mt-auto flex items-center gap-1.5 pt-4 text-xs text-muted-foreground">
                      {p.kind === "app" ? (
                        <>
                          <AppWindow className="size-3.5 shrink-0" aria-hidden />
                          <span className="truncate">{projectSource(p)}</span>
                        </>
                      ) : (
                        <>
                          <GitBranch className="size-3.5 shrink-0" aria-hidden />
                          <span className="truncate">{p.branch}</span>
                          <span className="ml-auto truncate">{p.repo.split("/")[0]}</span>
                        </>
                      )}
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
      {manager && <OnboardDialog workspaceId={workspace.id} open={onboarding} onOpenChange={setOnboarding} />}
    </div>
  );
}
