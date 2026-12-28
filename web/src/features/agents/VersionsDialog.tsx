import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useAgentVersionsQuery, useRestoreAgentMutation, type Agent } from "@/features/agents/agentsApi";

/** An agent's saved versions. Restoring one saves it again as the newest, so nothing is lost. */
export function VersionsDialog({
  workspaceId,
  agent,
  onClose,
}: {
  workspaceId: string;
  agent: Agent;
  onClose: () => void;
}) {
  const versions = useAgentVersionsQuery(
    { workspaceId, agentId: agent.id },
    { refetchOnMountOrArgChange: true },
  );
  const [restore, { isLoading }] = useRestoreAgentMutation();
  const back = async (version: number) => {
    try {
      await restore({ workspaceId, agentId: agent.id, restore: version, version: agent.version }).unwrap();
      toast.success(`Version ${version} is back`);
      onClose();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Versions of {agent.name}</DialogTitle>
          <DialogDescription>Restoring one saves it as the newest version.</DialogDescription>
        </DialogHeader>
        {versions.isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
        {versions.error && <p className="text-sm text-destructive">{errorMessage(versions.error)}</p>}
        <ul className="space-y-3">
          {versions.data?.map((v) => (
            <li key={v.version} className="rounded-xl border p-3">
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm font-medium">
                  Version {v.version}
                  <span className="ml-2 font-normal text-muted-foreground">
                    {new Date(v.createdAt).toLocaleString()}
                    {v.savedBy && ` · ${v.savedBy}`}
                  </span>
                </p>
                {v.version === agent.version ? (
                  <span className="text-xs text-muted-foreground">In use</span>
                ) : (
                  <Button size="sm" variant="outline" disabled={isLoading} onClick={() => back(v.version)}>
                    Restore
                  </Button>
                )}
              </div>
              <details className="mt-1 text-sm">
                <summary className="cursor-pointer text-muted-foreground">
                  {v.name}: {v.useFor}
                </summary>
                <p className="mt-2 max-h-60 overflow-y-auto whitespace-pre-wrap">{v.instructions}</p>
              </details>
            </li>
          ))}
        </ul>
      </DialogContent>
    </Dialog>
  );
}
