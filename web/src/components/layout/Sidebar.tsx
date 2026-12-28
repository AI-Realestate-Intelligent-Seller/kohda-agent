import { Bot, FolderGit2, Home, Settings, SquarePen } from "lucide-react";
import { NavLink } from "react-router";

import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { UserMenu } from "@/features/auth/UserMenu";
import { ThreadList } from "@/features/chat/ThreadList";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";
import { WorkspaceSwitcher } from "@/features/workspaces/WorkspaceSwitcher";
import { cn } from "@/lib/utils";
import { inPanel } from "@/lib/panel";

function NavItem({
  to,
  icon: Icon,
  label,
  end,
}: {
  to: string;
  icon: typeof Home;
  label: string;
  end?: boolean;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        cn(
          "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors",
          isActive
            ? "bg-accent font-medium text-accent-foreground"
            : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
        )
      }
    >
      <Icon className="size-4" aria-hidden />
      {label}
    </NavLink>
  );
}

export function Sidebar() {
  const workspace = useCurrentWorkspace();
  const base = `/w/${workspace.id}`;
  return (
    <div className="flex h-full w-full flex-col">
      <div className="p-3">{!inPanel() && <WorkspaceSwitcher />}</div>
      <div className="space-y-1 px-3">
        <Button asChild className="mb-2 w-full justify-start gap-2" size="sm">
          <NavLink to={`${base}/chat`} end>
            <SquarePen className="size-4" aria-hidden />
            New chat
          </NavLink>
        </Button>
        {!inPanel() && ( // an app's chat panel: chats only (the team's pages aren't theirs)
          <>
            <NavItem to={base} end icon={Home} label="Home" />
            <NavItem to={`${base}/agents`} icon={Bot} label="Agents" />
            <NavItem to={`${base}/projects`} icon={FolderGit2} label="Projects" />
            <NavItem to={`${base}/settings`} icon={Settings} label="Settings" />
          </>
        )}
      </div>
      <p className="mt-5 mb-1 px-5 text-xs font-medium text-muted-foreground">Recent chats</p>
      <ScrollArea className="min-h-0 flex-1 px-3">
        <ThreadList />
      </ScrollArea>
      <div className="border-t border-sidebar-border p-3">{!inPanel() && <UserMenu />}</div>
    </div>
  );
}
