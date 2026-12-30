import { Bot, Check, ChevronDown, Settings2 } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAgentsQuery, type Agent } from "@/features/agents/agentsApi";
import { newChatPath } from "@/features/chat/useAsk";
import { inPanel } from "@/lib/panel";
import { cn } from "@/lib/utils";

type Props = {
  workspaceId: string;
  disabled: boolean;
  /** Inside the message box: small, and gone when there is nothing to pick. */
  small?: boolean;
  /** The chat that is open, and its agent. A chat keeps its agent, so picking another starts a new chat. */
  chat?: { agent: { id: string; name: string } | null };
};

/** Which agent a new chat is with (?agent=…). A chat has an agent or a project, so picking one clears the other. */
export function AgentPicker({ workspaceId, disabled, small, chat }: Props) {
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const inApp = inPanel();
  const selected = chat ? (chat.agent?.id ?? "") : search.get("project") ? "" : (search.get("agent") ?? "");
  const { currentData, isFetching, isError } = useAgentsQuery(workspaceId, {
    refetchOnMountOrArgChange: true,
  });
  const agents = currentData?.agents ?? [];
  const current = agents.find((a) => a.id === selected);
  const manage = !inApp || currentData?.canManage === true;
  const label = current
    ? current.name
    : chat?.agent
      ? chat.agent.name
      : selected
        ? isFetching
          ? "Loading agent…"
          : "Agent unavailable"
        : "No agent";

  if (small && !agents.length && !manage) return null;

  const choose = (id: string) => {
    if (chat) {
      if (id !== selected) navigate(newChatPath(workspaceId, { agentId: id }));
      return;
    }
    const next = new URLSearchParams(search);
    next.delete("agent");
    if (id) {
      next.delete("project");
      next.set("agent", id);
    }
    setSearch(next, { replace: true });
  };
  const group = (title: string, list: Agent[]) =>
    list.length > 0 && (
      <>
        <DropdownMenuSeparator />
        <DropdownMenuLabel className="text-xs text-muted-foreground">{title}</DropdownMenuLabel>
        {list.map((a) => (
          <DropdownMenuItem
            key={a.id}
            onSelect={() => choose(a.id)}
            className="gap-3 rounded-lg p-2.5"
            title={a.useFor}
          >
            <Bot className="text-primary!" />
            <span className="min-w-0">
              <span className="block truncate">{a.name}</span>
              <span className="block truncate text-xs text-muted-foreground">{a.useFor}</span>
            </span>
            {selected === a.id && <Check className="ml-auto" />}
          </DropdownMenuItem>
        ))}
      </>
    );

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant={small ? "ghost" : "outline"}
          disabled={disabled}
          aria-label={`Chat agent: ${label}`}
          className={cn(
            "group rounded-xl data-[state=open]:bg-accent",
            small
              ? "h-9 max-w-40 min-w-0 shrink gap-1.5 px-2 text-xs"
              : "mb-2 max-w-[min(100%,15rem)] gap-2 px-3",
          )}
        >
          <Bot className={selected ? "text-primary" : "text-muted-foreground"} />
          <span className="truncate">{small && !selected ? "AI agent" : label}</span>
          <ChevronDown className="size-3.5 text-muted-foreground transition-transform group-data-[state=open]:rotate-180" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        sideOffset={6}
        className="max-h-96 w-72 max-w-[90vw] rounded-2xl p-1.5 shadow-lg"
      >
        <DropdownMenuItem onSelect={() => choose("")} className="gap-3 rounded-lg p-2.5">
          <Bot /> No agent {!selected && <Check className="ml-auto" />}
        </DropdownMenuItem>
        {inApp ? (
          <>
            {group(
              chat ? "Starts a new chat with" : "AI agents",
              agents.filter((a) => a.shared),
            )}
            {group(
              "Off for everyone else",
              agents.filter((a) => !a.shared),
            )}
          </>
        ) : (
          <>
            {group(
              "Mine",
              agents.filter((a) => !a.shared),
            )}
            {group(
              "Shared with the workspace",
              agents.filter((a) => a.shared),
            )}
          </>
        )}
        {!agents.length && (
          <p className="px-2 py-3 text-sm text-muted-foreground">
            {isError ? "Couldn’t load agents" : isFetching ? "Loading agents…" : "No agents yet"}
          </p>
        )}
        {manage && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem asChild className="gap-3 rounded-lg p-2.5">
              <Link to={`/w/${workspaceId}/agents`}>
                <Settings2 /> {inApp ? "Manage AI agents" : "Manage agents"}
              </Link>
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
