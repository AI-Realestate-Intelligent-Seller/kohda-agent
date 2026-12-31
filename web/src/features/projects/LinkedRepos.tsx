import { GitFork, Loader2, Plus, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { CollapsibleCard } from "@/components/common/CollapsibleCard";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { BranchPicker } from "@/features/projects/BranchPicker";
import {
  useGithubReposQuery,
  useLinkedSuggestionsQuery,
  useLinkRepoMutation,
  useSetMainRepoMutation,
  useUnlinkRepoMutation,
} from "@/features/projects/projectsApi";
import type { Project } from "@/features/projects/types";

type Props = { workspaceId: string; project: Project; canManage: boolean; runActive: boolean };

/** The repos that make up the app: the main one, and others like its backend. Kohda suggests the likely one. Any of them
 * can be made the main one. While onboarding runs, adding or taking one out starts it again. */
export function LinkedRepos({ workspaceId, project, canManage, runActive }: Props) {
  const args = { workspaceId, projectId: project.id };
  const linked = project.linked ?? [];
  const suggestions = useLinkedSuggestionsQuery(args, { skip: !canManage || runActive });
  const [link, linking] = useLinkRepoMutation();
  const [unlink, unlinking] = useUnlinkRepoMutation();
  const [makeMain, making] = useSetMainRepoMutation();
  const busy = linking.isLoading || unlinking.isLoading || making.isLoading;
  const [dismissed, setDismissed] = useState<string[]>([]);
  const [picking, setPicking] = useState(false);
  const picker = { workspaceId, project, canManage, busy: runActive || busy };
  const shown = (suggestions.data?.suggestions ?? []).filter((s) => !dismissed.includes(s.repo));

  const add = async (repo: string, branch?: string) => {
    try {
      await link({ ...args, repo, branch }).unwrap();
      setPicking(false);
      toast.success(`Added ${repo}. Kohda is reading it now.`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const remove = async (repo: string) => {
    try {
      await unlink({ ...args, repo }).unwrap();
      toast.success(`Took ${repo} out`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const main = async (repo: string) => {
    try {
      await makeMain({ ...args, repo }).unwrap();
      toast.success(`${repo} is the main repo now`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  if (!linked.length && !shown.length && !canManage) return null;
  return (
    <CollapsibleCard
      title="Repos in this app"
      hint={
        shown.length ? (
          <Badge variant="secondary">Is one missing?</Badge>
        ) : linked.length ? (
          `${linked.length + 1} repos · main: ${project.repo.split("/")[1]}`
        ) : (
          project.repo.split("/")[1]
        )
      }
    >
      <div className="space-y-3 text-sm">
        <p className="text-muted-foreground">
          If the app's pages and its server are in different repos, add the other one. Kohda then reads them
          together, and coding tasks can change both. Coding tasks start from the main repo, and show its
          preview.
          {runActive && " Adding or taking one out now starts the onboarding again."}
        </p>
        <ul className="divide-y rounded-md border">
          <li className="flex flex-wrap items-center gap-2 p-2">
            <GitFork className="size-4 text-muted-foreground" />
            <span className="min-w-0 font-medium [overflow-wrap:anywhere]">{project.repo}</span>
            <BranchPicker {...picker} repo={project.repo} branch={project.branch} />
            <span className="text-muted-foreground">main repo</span>
          </li>
          {linked.map((r) => (
            <li key={r.repo} className="flex flex-wrap items-center gap-2 p-2">
              <GitFork className="size-4 text-muted-foreground" />
              <span className="min-w-0 font-medium [overflow-wrap:anywhere]">{r.repo}</span>
              <BranchPicker {...picker} repo={r.repo} branch={r.branch} />
              {canManage && (
                <span className="ml-auto flex items-center gap-1">
                  <Button
                    size="sm"
                    variant="outline"
                    aria-label={`Make ${r.repo} the main repo`}
                    disabled={busy}
                    onClick={() => main(r.repo)}
                  >
                    Make main
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label={`Take ${r.repo} out`}
                    disabled={busy}
                    onClick={() => remove(r.repo)}
                  >
                    <X className="size-4" />
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>

        {canManage &&
          shown.map((s) => (
            <Alert key={s.repo}>
              <AlertDescription className="space-y-2">
                <p>
                  Is <b>{s.repo}</b> your app's backend? {s.why}
                </p>
                <div className="flex gap-2">
                  <Button size="sm" disabled={busy} onClick={() => add(s.repo, s.branch)}>
                    {linking.isLoading && <Loader2 className="size-4 animate-spin" />} Yes, add it
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setDismissed((d) => [...d, s.repo])}>
                    No
                  </Button>
                </div>
              </AlertDescription>
            </Alert>
          ))}

        {canManage &&
          (picking ? (
            <RepoPicker
              workspaceId={workspaceId}
              taken={[project.repo, ...linked.map((r) => r.repo)]}
              busy={busy}
              onPick={(repo, branch) => add(repo, branch)}
              onClose={() => setPicking(false)}
            />
          ) : (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => setPicking(true)}>
              <Plus className="size-4" /> Add another repo
            </Button>
          ))}
      </div>
    </CollapsibleCard>
  );
}

/** Find one more repo of the app. */
export function RepoPicker({
  workspaceId,
  taken,
  busy,
  onPick,
  onClose,
}: {
  workspaceId: string;
  taken: string[];
  busy: boolean;
  onPick: (repo: string, branch: string) => void;
  onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const repos = useGithubReposQuery({ workspaceId });
  const lower = taken.map((t) => t.toLowerCase());
  const found = (repos.data ?? [])
    .filter((r) => !lower.includes(r.fullName.toLowerCase()))
    .filter((r) => r.fullName.toLowerCase().includes(q.trim().toLowerCase()))
    .slice(0, 8);
  return (
    <div className="space-y-2 rounded-md border p-2">
      <div className="flex gap-2">
        <Input autoFocus placeholder="Find your repo" value={q} onChange={(e) => setQ(e.target.value)} />
        <Button size="icon" variant="ghost" aria-label="Close" onClick={onClose}>
          <X className="size-4" />
        </Button>
      </div>
      {repos.isLoading && <p className="text-muted-foreground">Loading your repos…</p>}
      {repos.error && <p className="text-destructive">{errorMessage(repos.error)}</p>}
      <ul className="divide-y">
        {found.map((r) => (
          <li key={r.fullName} className="flex items-center gap-2 py-1">
            <span className="min-w-0 [overflow-wrap:anywhere]">{r.fullName}</span>
            <Button
              size="sm"
              variant="outline"
              className="ml-auto"
              disabled={busy}
              onClick={() => onPick(r.fullName, r.defaultBranch)}
            >
              Add
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}
