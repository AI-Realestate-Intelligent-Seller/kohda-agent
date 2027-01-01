import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConnectionsCard } from "@/features/connections/ConnectionsCard";
import { useConnectedNotice } from "@/features/connections/useConnectedNotice";
import { KohdaSettingsCard } from "@/features/settings/KohdaSettingsCard";
import { MembersCard } from "@/features/settings/MembersCard";
import { SlackCard } from "@/features/slack/SlackCard";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";
import { WorkspaceForm } from "@/features/workspaces/WorkspaceForm";
import { useRenameWorkspaceMutation } from "@/features/workspaces/workspacesApi";

export function SettingsPage() {
  const workspace = useCurrentWorkspace();
  const canEdit = workspace.role === "owner" || workspace.role === "admin";
  const [rename, renameState] = useRenameWorkspaceMutation();
  useConnectedNotice(workspace.id);

  const onRename = async ({ name }: { name: string }) => {
    try {
      await rename({ id: workspace.id, name }).unwrap();
      toast.success("Workspace renamed");
    } catch (error) {
      toast.error(errorMessage(error));
    }
  };

  // `relative`, as on every page: without it hidden labels inside (sr-only) stick out below and the window scrolls too
  return (
    <div className="relative h-full overflow-y-auto">
      <div className="mx-auto max-w-2xl space-y-6 px-4 py-10">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
          <p className="mt-1 text-sm text-muted-foreground">Manage {workspace.name}.</p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Workspace</CardTitle>
            <CardDescription>
              {canEdit ? "Its name, as everyone in it sees it." : "Only owners and admins can rename it."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {canEdit ? (
              <WorkspaceForm
                key={workspace.id}
                defaultName={workspace.name}
                submitLabel="Save"
                busy={renameState.isLoading}
                onSubmit={onRename}
              />
            ) : (
              <p className="text-sm">{workspace.name}</p>
            )}
          </CardContent>
        </Card>

        <ConnectionsCard workspace={workspace} />
        {canEdit && <SlackCard workspace={workspace} />}
        <MembersCard workspace={workspace} />
        <KohdaSettingsCard workspace={workspace} />
      </div>
    </div>
  );
}
