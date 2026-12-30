import { AlertCircle, GitBranch, Lock, Search } from "lucide-react";
import { useDeferredValue, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { connectUrl, useConnectionsQuery } from "@/features/connections/connectionsApi";
import { OrgAccess } from "@/features/connections/OrgAccess";
import { parseRepoLink } from "@/features/projects/format";
import {
  useCreateProjectMutation,
  useGithubBranchesQuery,
  useGithubReposQuery,
} from "@/features/projects/projectsApi";
import { cn } from "@/lib/utils";

type Props = { workspaceId: string; open: boolean; onOpenChange: (open: boolean) => void };

/**
 * Onboard your agent: pick one of the person's GitHub repositories (or paste a link), pick a branch (the default is
 * chosen), Start. The project page then shows each step live.
 */
export function OnboardDialog({ workspaceId, open, onOpenChange }: Props) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const [branch, setBranch] = useState<string | null>(null);
  const deferred = useDeferredValue(query);
  const pasted = useMemo(() => (query.includes("/") ? parseRepoLink(query) : null), [query]);
  // again on coming back from GitHub, where they may have given an organization access
  const repos = useGithubReposQuery({ workspaceId }, { skip: !open, refetchOnFocus: true });
  const connections = useConnectionsQuery(workspaceId, { skip: !open });
  const repo = picked ?? pasted?.repo ?? null;
  const branches = useGithubBranchesQuery({ workspaceId, repo: repo ?? "" }, { skip: !open || !repo });
  const [create, createState] = useCreateProjectMutation();

  const notConnected =
    repos.error &&
    (repos.error as { data?: { error?: { code?: string } } }).data?.error?.code === "github_not_connected";
  const matches = useMemo(() => {
    const q = deferred.trim().toLowerCase();
    const list = repos.data ?? [];
    return (q && !pasted ? list.filter((r) => r.fullName.toLowerCase().includes(q)) : list).slice(0, 50);
  }, [repos.data, deferred, pasted]);
  const chosenBranch = branch ?? pasted?.branch ?? branches.data?.defaultBranch ?? null;

  const reset = () => {
    setQuery("");
    setPicked(null);
    setBranch(null);
  };

  const start = async () => {
    if (!repo) return;
    try {
      const project = await create({ workspaceId, repo, branch: chosenBranch ?? undefined }).unwrap();
      onOpenChange(false);
      reset();
      navigate(`/w/${workspaceId}/projects/${project.id}`);
    } catch (error) {
      const data = (error as { data?: { error?: { code?: string; details?: { projectId?: string } } } }).data;
      if (data?.error?.code === "already_onboarded" && data.error.details?.projectId) {
        onOpenChange(false);
        reset();
        toast.info("That repo and branch is already a project here.");
        navigate(`/w/${workspaceId}/projects/${data.error.details.projectId}`);
        return;
      }
      toast.error(errorMessage(error));
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next);
        if (!next) reset();
      }}
    >
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Onboard your agent</DialogTitle>
          <DialogDescription>
            Kohda reads the code once, learns what the app does, and shows you what it learned to check.
          </DialogDescription>
        </DialogHeader>

        {notConnected ? (
          <Alert>
            <AlertCircle className="size-4" />
            <AlertDescription className="flex flex-col items-start gap-2">
              Connect GitHub first, so Kohda can read your repositories as you.
              <Button asChild size="sm">
                <a href={connectUrl("github", workspaceId, `/w/${workspaceId}/projects`)}>Connect GitHub</a>
              </Button>
            </AlertDescription>
          </Alert>
        ) : (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="repo-search">Repository</Label>
              <div className="relative">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="repo-search"
                  className="pl-8"
                  placeholder="Search your repos, or paste a GitHub link"
                  value={picked ?? query}
                  onChange={(e) => {
                    setPicked(null);
                    setBranch(null);
                    setQuery(e.target.value);
                  }}
                  autoComplete="off"
                />
              </div>
              {!picked && !pasted && (
                <ul
                  className="max-h-56 overflow-y-auto rounded-md border"
                  aria-label="Your repositories"
                  aria-busy={repos.isFetching}
                >
                  {repos.isLoading && (
                    <li className="p-3 text-sm text-muted-foreground">Loading your repositories…</li>
                  )}
                  {repos.error && !notConnected && (
                    <li className="p-3 text-sm text-destructive">{errorMessage(repos.error)}</li>
                  )}
                  {repos.data && !matches.length && (
                    <li className="p-3 text-sm text-muted-foreground">
                      No repository matches. You can paste its link.
                    </li>
                  )}
                  {matches.map((r) => (
                    <li key={r.fullName}>
                      <button
                        type="button"
                        onClick={() => {
                          setPicked(r.fullName);
                          setBranch(null);
                        }}
                        className="flex w-full items-start gap-2 px-3 py-2 text-left text-sm hover:bg-accent focus-visible:bg-accent focus-visible:outline-none"
                      >
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-1.5 font-medium">
                            {r.fullName}
                            {r.private && (
                              <Lock className="size-3 text-muted-foreground" aria-label="Private" />
                            )}
                          </span>
                          {r.description && (
                            <span className="line-clamp-1 text-xs text-muted-foreground">
                              {r.description}
                            </span>
                          )}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <OrgAccess app={connections.data?.find((c) => c.provider === "github")} />
            </div>

            {repo && (
              <div className="space-y-1.5">
                <Label htmlFor="branch">Branch</Label>
                <div className="flex items-center gap-2">
                  <GitBranch className="size-4 text-muted-foreground" aria-hidden />
                  <select
                    id="branch"
                    className={cn(
                      "h-9 min-w-0 flex-1 rounded-md border border-input bg-transparent px-2 text-sm shadow-xs",
                      "focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                    )}
                    value={chosenBranch ?? ""}
                    onChange={(e) => setBranch(e.target.value)}
                    disabled={!branches.data}
                  >
                    {!branches.data && (
                      <option value="">{branches.isFetching ? "Loading branches…" : "—"}</option>
                    )}
                    {branches.data?.branches.map((b) => (
                      <option key={b} value={b}>
                        {b}
                        {b === branches.data?.defaultBranch ? " (default)" : ""}
                      </option>
                    ))}
                  </select>
                </div>
                {branches.error && <p className="text-xs text-destructive">{errorMessage(branches.error)}</p>}
              </div>
            )}

            <p className="rounded-md bg-muted/50 p-2.5 text-xs text-muted-foreground">
              Everyone in this workspace can ask Kohda about this code. Secret files (.env, keys) are never
              read, and Kohda never changes the repository.
            </p>
          </div>
        )}

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            onClick={start}
            disabled={!repo || !chosenBranch || !!branches.error || createState.isLoading || !!notConnected}
          >
            {createState.isLoading ? "Starting…" : "Start"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
