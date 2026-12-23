import { Check, ChevronsUpDown, Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useMeQuery } from "@/features/auth/authApi";
import { CreateWorkspaceDialog } from "@/features/workspaces/CreateWorkspaceDialog";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

function Initial({ name }: { name: string }) {
  return (
    <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary/10 text-xs font-semibold text-primary">
      {name.trim().charAt(0).toUpperCase() || "?"}
    </span>
  );
}

export function WorkspaceSwitcher() {
  const navigate = useNavigate();
  const current = useCurrentWorkspace();
  const { data } = useMeQuery();
  const [creating, setCreating] = useState(false);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger className="flex w-full items-center gap-2.5 rounded-lg p-1.5 text-left outline-none hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring">
          <Initial name={current.name} />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-semibold">{current.name}</span>
            <span className="block text-xs text-muted-foreground capitalize">{current.role}</span>
          </span>
          <ChevronsUpDown className="size-4 text-muted-foreground" aria-hidden />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-64">
          <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
            Workspaces
          </DropdownMenuLabel>
          {data?.workspaces.map((w) => (
            <DropdownMenuItem key={w.id} onSelect={() => navigate(`/w/${w.id}`)} className="gap-2.5">
              <Initial name={w.name} />
              <span className="flex-1 truncate">{w.name}</span>
              {w.id === current.id && <Check className="size-4" aria-label="Current" />}
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setCreating(true)} className="gap-2.5">
            <span className="flex size-7 items-center justify-center rounded-md border border-dashed">
              <Plus className="size-4" aria-hidden />
            </span>
            New workspace
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <CreateWorkspaceDialog open={creating} onOpenChange={setCreating} />
    </>
  );
}
