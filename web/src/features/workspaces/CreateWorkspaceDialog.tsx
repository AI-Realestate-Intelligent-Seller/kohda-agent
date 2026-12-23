import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useCreateWorkspace } from "@/features/workspaces/useCreateWorkspace";
import { WorkspaceForm } from "@/features/workspaces/WorkspaceForm";

type Props = { open: boolean; onOpenChange: (open: boolean) => void };

export function CreateWorkspaceDialog({ open, onOpenChange }: Props) {
  const { submit, busy } = useCreateWorkspace(() => onOpenChange(false));
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>New workspace</DialogTitle>
          <DialogDescription>One for each project or team. You'll be its owner.</DialogDescription>
        </DialogHeader>
        {open && <WorkspaceForm submitLabel="Create workspace" busy={busy} onSubmit={submit} />}
      </DialogContent>
    </Dialog>
  );
}
