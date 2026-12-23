import { NavLink } from "react-router";

import { Skeleton } from "@/components/ui/skeleton";
import { useThreadsQuery } from "@/features/chat/chatApi";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";
import { cn } from "@/lib/utils";

/** The workspace's recent chats in the sidebar, newest first. */
export function ThreadList() {
  const workspace = useCurrentWorkspace();
  const { data, isLoading } = useThreadsQuery({ workspaceId: workspace.id });
  if (isLoading) {
    return (
      <div className="space-y-2 px-2 py-1">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-5 w-full" />
        ))}
      </div>
    );
  }
  if (!data?.length) return <p className="px-2.5 py-1 text-xs text-muted-foreground">No chats yet.</p>;
  return (
    <nav aria-label="Recent chats" className="space-y-0.5 pb-3">
      {data.map((t) => (
        <NavLink
          key={t.id}
          to={`/w/${workspace.id}/chat/${t.id}`}
          className={({ isActive }) =>
            cn(
              "block truncate rounded-md px-2.5 py-1.5 text-sm transition-colors",
              isActive ? "bg-accent text-accent-foreground" : "text-sidebar-foreground/80 hover:bg-accent/60",
            )
          }
          title={t.title}
        >
          {t.title}
        </NavLink>
      ))}
    </nav>
  );
}
