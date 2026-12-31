import { ChevronDown, GitBranch } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { useGithubBranchesQuery, useRerunMutation } from "@/features/projects/projectsApi";
import type { Project } from "@/features/projects/types";

type Props = {
  workspaceId: string;
  project: Project;
  repo: string;
  branch: string;
  canManage: boolean;
  /** Onboarding is running: one thing at a time. */
  busy: boolean;
};

/** The branch of one of the project's repos. Owners and admins press it to change to another one: Kohda reads that
 * branch, shows its details, and an approved project's chatbot goes along. */
export function BranchPicker({ workspaceId, project, repo, branch, canManage, busy }: Props) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState(branch);
  const branches = useGithubBranchesQuery(
    { workspaceId, repo },
    { skip: !open, refetchOnMountOrArgChange: true },
  );
  const [rerun, state] = useRerunMutation();
  const names = branches.data?.branches ?? [];
  const id = `branch-${repo}`;

  if (!canManage)
    return (
      <span className="inline-flex items-center gap-1">
        <GitBranch className="size-3.5" aria-hidden />
        {branch}
      </span>
    );

  const change = async () => {
    try {
      await rerun({ workspaceId, projectId: project.id, repo, branch: picked }).unwrap();
      setOpen(false);
      toast.success(`Kohda is reading ${picked}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <>
      <button
        type="button"
        aria-label={`Change the branch of ${repo}, now ${branch}`}
        title="Change branch"
        disabled={busy}
        onClick={() => {
          setPicked(branch);
          setOpen(true);
        }}
        className="inline-flex max-w-full items-center gap-1 rounded-md border px-2 py-0.5 text-foreground hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-60"
      >
        <GitBranch className="size-3.5 shrink-0" aria-hidden />
        <span className="truncate">{branch}</span>
        <ChevronDown className="size-3.5 shrink-0" aria-hidden />
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Change branch</DialogTitle>
            <DialogDescription>
              Kohda reads the new branch and shows its details here.{" "}
              {project.approvedProfileId
                ? "Your chatbot then uses them by itself, new actions included."
                : "You then check them, as you do the first time."}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor={id} className="[overflow-wrap:anywhere]">
              Branch of {repo}
            </Label>
            <select
              id={id}
              className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm shadow-xs focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              value={picked}
              disabled={!branches.data}
              onChange={(e) => setPicked(e.target.value)}
            >
              {!names.includes(branch) && (
                <option value={branch}>{branches.isFetching ? "Loading branches…" : branch}</option>
              )}
              {names.map((b) => (
                <option key={b} value={b}>
                  {b}
                  {b === branch ? " (now)" : b === branches.data?.defaultBranch ? " (default)" : ""}
                </option>
              ))}
            </select>
            {branches.error && <p className="text-xs text-destructive">{errorMessage(branches.error)}</p>}
          </div>
          <p className="text-xs text-muted-foreground">
            Everything stays on {branch} until the new branch has been read, and if reading it fails. Actions
            you switched on or off stay that way. Words you changed in the old details are not carried over.
          </p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={change} disabled={picked === branch || !branches.data || state.isLoading}>
              {state.isLoading ? "Starting…" : "Change branch"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
