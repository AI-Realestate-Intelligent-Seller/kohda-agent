import {
  AlertCircle,
  AppWindow,
  ArrowLeft,
  GitBranch,
  Lock,
  MessageSquare,
  RotateCw,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { CodingDesk } from "@/features/coding/CodingDesk";
import { DatabaseCard } from "@/features/database/DatabaseCard";
import { KohdaPreview } from "@/features/panel/KohdaPreview";
import { useVisitorsQuery } from "@/features/visitors/visitorsApi";
import { WebsiteCard } from "@/features/visitors/WebsiteCard";
import { PanelSettings } from "@/features/panel/PanelSettings";
import { LinkedRepos } from "@/features/projects/LinkedRepos";
import { ProjectStatusBadge } from "@/features/projects/ProjectStatusBadge";
import {
  useCancelRunMutation,
  useDeleteProjectMutation,
  useEditProfileMutation,
  useGithubBranchesQuery,
  useProfileQuery,
  useProjectQuery,
  useRerunMutation,
} from "@/features/projects/projectsApi";
import { ReviewPanel } from "@/features/projects/ReviewPanel";
import { RunProgress } from "@/features/projects/RunProgress";
import { formatCost, projectName, projectSource } from "@/features/projects/format";
import { isActive } from "@/features/projects/types";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

/** One project: onboarding live while it runs, then the review; chat about it, run it again, delete it. */
export function ProjectPage() {
  const { projectId = "" } = useParams();
  const workspace = useCurrentWorkspace();
  const navigate = useNavigate();
  const manager = workspace.role === "owner" || workspace.role === "admin";
  const project = useProjectQuery({ workspaceId: workspace.id, projectId });
  const running = isActive(project.data?.latestRun);
  // while onboarding runs, a second subscription polls the project (its steps move on live)
  useProjectQuery({ workspaceId: workspace.id, projectId }, { pollingInterval: 1500, skip: !running });
  const hasProfile = !!project.data?.latestProfileId;
  const profile = useProfileQuery({ workspaceId: workspace.id, projectId }, { skip: !hasProfile });
  const [cancel, cancelState] = useCancelRunMutation();
  const [rerun, rerunState] = useRerunMutation();
  const [remove, removeState] = useDeleteProjectMutation();
  const [edit, editState] = useEditProfileMutation();
  const [addSite, setAddSite] = useState(false);
  const website = hasProfile && !!project.data?.website && project.data.kind !== "app";
  const visitors = useVisitorsQuery(
    { workspaceId: workspace.id, projectId },
    { skip: !hasProfile || website || project.data?.kind === "app" },
  );
  const hasSite = !!(visitors.data?.enabled || visitors.data?.install || visitors.data?.messages.length);
  const [deleting, setDeleting] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [branch, setBranch] = useState<string | null>(null);
  const branches = useGithubBranchesQuery(
    { workspaceId: workspace.id, repo: project.data?.repo ?? "" },
    { skip: !rerunning || !project.data },
  );

  // when a run finishes with a new profile, load it
  const latestProfile = project.data?.latestProfileId;
  const { refetch: refetchProfile } = profile;
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running && latestProfile) void refetchProfile();
    wasRunning.current = running;
  }, [latestProfile, running, refetchProfile]);

  if (project.isLoading) return <FullPageSpinner label="Opening the project" />;
  if (project.error || !project.data) {
    return (
      <div className="mx-auto max-w-xl p-8">
        <Alert variant="destructive">
          <AlertCircle className="size-4" />
          <AlertDescription>{errorMessage(project.error)}</AlertDescription>
        </Alert>
      </div>
    );
  }
  const p = project.data;
  const isApp = p.kind === "app"; // it sends its own description: no repo, no runs, no code to change
  const run = p.latestRun;
  // with several repos, the commit the main one was read at (none until it has been)
  const read = run?.stats.repos;
  const sha = read
    ? read.find((r) => r.repo.toLowerCase() === p.repo.toLowerCase())?.sha
    : p.linked?.length
      ? null
      : run?.commitSha;
  const showRun =
    run && (running || !hasProfile || ["failed", "cancelled", "interrupted"].includes(run.status));

  const onCancel = async () => {
    if (!run) return;
    try {
      await cancel({ workspaceId: workspace.id, projectId, runId: run.id }).unwrap();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const onRerun = async () => {
    try {
      await rerun({ workspaceId: workspace.id, projectId, branch: branch ?? p.branch }).unwrap();
      setRerunning(false);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const notWebsite = async () => {
    try {
      await edit({
        workspaceId: workspace.id,
        projectId,
        profileId: p.latestProfileId ?? "",
        edits: { website: false },
      }).unwrap();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const onDelete = async () => {
    try {
      await remove({ workspaceId: workspace.id, projectId }).unwrap();
      navigate(`/w/${workspace.id}/projects`, { replace: true });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const repos = !isApp && (
    <LinkedRepos workspaceId={workspace.id} project={p} canManage={manager} runActive={running} />
  );
  const review = hasProfile && profile.data && (
    <ReviewPanel
      key={profile.data.latest.id}
      workspaceId={workspace.id}
      projectId={p.id}
      review={profile.data}
      canEdit={manager}
      runActive={running}
      app={isApp}
    />
  );
  const codingDesk = hasProfile && !isApp && (
    <CodingDesk
      workspaceId={workspace.id}
      projectId={p.id}
      canManage={manager}
      repo={p.repo}
      branch={p.branch}
    />
  );

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-3xl space-y-6 px-4 py-8">
        <Link
          to={`/w/${workspace.id}/projects`}
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" />
          Projects
        </Link>

        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight">{projectName(p.name)}</h1>
              <ProjectStatusBadge status={p.status} />
            </div>
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
              {isApp ? (
                <>
                  <a
                    className="flex items-center gap-1 hover:underline"
                    href={p.appUrl}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <AppWindow className="size-3.5" aria-hidden />
                    {projectSource(p)}
                  </a>
                  {p.packAt && <span>Skills sent {new Date(p.packAt).toLocaleString()}</span>}
                </>
              ) : (
                <>
                  <a
                    className="flex items-center gap-1 hover:underline"
                    href={`https://github.com/${p.repo}/tree/${encodeURIComponent(p.branch)}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {p.private && <Lock className="size-3.5" aria-label="Private" />}
                    {p.repo}
                  </a>
                  <span className="flex items-center gap-1">
                    <GitBranch className="size-3.5" aria-hidden />
                    {p.branch}
                    {sha && ` @ ${sha.slice(0, 7)}`}
                  </span>
                </>
              )}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {hasProfile && (
              <Button onClick={() => navigate(`/w/${workspace.id}/chat?project=${encodeURIComponent(p.id)}`)}>
                <MessageSquare className="size-4" />
                Chat about it
              </Button>
            )}
            {manager && (
              <>
                {!isApp && (
                  <Button variant="outline" onClick={() => setRerunning(true)} disabled={running}>
                    <RotateCw className="size-4" />
                    Run again
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Delete project"
                  onClick={() => setDeleting(true)}
                >
                  <Trash2 className="size-4" />
                </Button>
              </>
            )}
          </div>
        </div>

        {showRun && run && (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">{running ? "Onboarding" : "Last onboarding"}</CardTitle>
            </CardHeader>
            <CardContent>
              <RunProgress
                run={run}
                canCancel={manager}
                cancelling={cancelState.isLoading}
                onCancel={onCancel}
              />
            </CardContent>
          </Card>
        )}

        {isApp && !hasProfile && (
          <Alert>
            <AlertDescription>
              This app hasn't sent its skills yet. In the app's admin, use Refresh skills.
            </AlertDescription>
          </Alert>
        )}
        {website ? (
          <>
            <WebsiteCard
              key={latestProfile}
              workspaceId={workspace.id}
              projectId={p.id}
              canManage={manager}
            />
            <details>
              <summary className="cursor-pointer text-sm text-muted-foreground">
                More: what Kohda learned, changes to the code, repos
              </summary>
              <div className="mt-4 space-y-6">
                {review}
                {codingDesk}
                {repos}
                {manager && (
                  <p className="text-sm text-muted-foreground">
                    Do people sign in here, or does it keep data?{" "}
                    <button
                      type="button"
                      className="underline"
                      disabled={editState.isLoading}
                      onClick={notWebsite}
                    >
                      This isn't a public website
                    </button>
                  </p>
                )}
              </div>
            </details>
          </>
        ) : (
          <>
            {hasProfile && profile.data && !isApp && !running && (
              <KohdaPreview
                key={`preview-${profile.data.latest.id}`}
                workspaceId={workspace.id}
                projectId={p.id}
                name={p.name}
                colours={
                  profile.data.latest.profile.colours.found ? profile.data.latest.profile.colours : null
                }
                canManage={manager}
              />
            )}
            {repos}
            {review}
            {codingDesk}
            {hasProfile && manager && !isApp && <DatabaseCard workspaceId={workspace.id} projectId={p.id} />}
            {hasProfile && (
              <PanelSettings workspaceId={workspace.id} projectId={p.id} canManage={manager} app={isApp} />
            )}
            {hasProfile &&
              !isApp &&
              (hasSite || addSite ? (
                <WebsiteCard workspaceId={workspace.id} projectId={p.id} canManage={manager} />
              ) : (
                manager &&
                visitors.data && (
                  <button
                    type="button"
                    className="text-sm text-muted-foreground underline"
                    onClick={() => setAddSite(true)}
                  >
                    Does this project also have a public website? Add a chat for its visitors
                  </button>
                )
              ))}
          </>
        )}
        {hasProfile && profile.isLoading && <FullPageSpinner label="Loading what Kohda learned" />}
        {hasProfile && profile.error && (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(profile.error)}</AlertDescription>
          </Alert>
        )}

        {!showRun && run && (
          <p className="text-xs text-muted-foreground">
            Last onboarded {new Date(run.finishedAt ?? run.createdAt).toLocaleString()} · cost{" "}
            {formatCost(run.costUsd)}
          </p>
        )}
      </div>

      <Dialog open={rerunning} onOpenChange={setRerunning}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Run onboarding again</DialogTitle>
            <DialogDescription>
              Kohda reads the branch's newest commit and shows you what changed. The approved profile stays in
              use until you approve the new one.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="rerun-branch">Branch</Label>
            <select
              id="rerun-branch"
              className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm shadow-xs focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              value={branch ?? p.branch}
              onChange={(e) => setBranch(e.target.value)}
            >
              {(branches.data?.branches ?? [p.branch]).map((b) => (
                <option key={b} value={b}>
                  {b}
                  {b === branches.data?.defaultBranch ? " (default)" : ""}
                </option>
              ))}
            </select>
            {branches.error && <p className="text-xs text-destructive">{errorMessage(branches.error)}</p>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRerunning(false)}>
              Cancel
            </Button>
            <Button onClick={onRerun} disabled={rerunState.isLoading}>
              {rerunState.isLoading ? "Starting…" : "Start"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={deleting}
        title={`Delete ${projectName(p.name)}?`}
        description={
          isApp
            ? "The app is disconnected: its chat stops working and Kohda forgets its skills. The app itself isn't touched."
            : "Kohda forgets this project: its profile, its copy of the code and its index. Chats about it stay, without the project. The repository itself isn't touched."
        }
        confirmLabel="Delete project"
        busy={removeState.isLoading}
        onConfirm={onDelete}
        onOpenChange={setDeleting}
      />
    </div>
  );
}
