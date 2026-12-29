import { Check, ChevronDown, Folder, MessageSquare } from "lucide-react";
import { useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuItem,
} from "@/components/ui/dropdown-menu";
import { projectName, projectSource } from "@/features/projects/format";
import { useProjectsQuery } from "@/features/projects/projectsApi";
import { isActive } from "@/features/projects/types";

export function ProjectPicker({ workspaceId, disabled }: { workspaceId: string; disabled: boolean }) {
  const [search, setSearch] = useSearchParams();
  const selected = search.get("project") ?? "";
  const {
    currentData: projects = [],
    isFetching,
    isError,
  } = useProjectsQuery(workspaceId, {
    refetchOnMountOrArgChange: true,
  });
  useProjectsQuery(workspaceId, {
    pollingInterval: 3000,
    skip: !projects.some((p) => isActive(p.latestRun)),
  });

  const current = projects.find((p) => p.id === selected);
  const label = current
    ? projectName(current.name)
    : selected
      ? isFetching
        ? "Loading project…"
        : "Project unavailable"
      : "General chat";
  const choose = (id: string) => {
    const next = new URLSearchParams(search);
    next.delete("agent"); // a chat has a project or an agent
    if (id) next.set("project", id);
    else next.delete("project");
    setSearch(next, { replace: true });
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          disabled={disabled}
          aria-label={`Chat project: ${label}`}
          className="group mb-2 max-w-[min(100%,15rem)] gap-2 rounded-xl px-3 data-[state=open]:bg-accent"
        >
          {selected ? (
            <Folder className="fill-sky-400/25 text-sky-600 dark:text-sky-400" />
          ) : (
            <MessageSquare className="text-muted-foreground" />
          )}
          <span className="truncate">{label}</span>
          <ChevronDown className="size-3.5 text-muted-foreground transition-transform group-data-[state=open]:rotate-180" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        sideOffset={6}
        className="w-64 max-w-[90vw] rounded-2xl p-1.5 shadow-lg"
      >
        <DropdownMenuItem onSelect={() => choose("")} className="gap-3 rounded-lg p-2.5">
          <MessageSquare /> General chat {!selected && <Check className="ml-auto" />}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel className="text-xs text-muted-foreground">Projects</DropdownMenuLabel>
        {projects.map((p) => {
          const name = projectName(p.name);
          const duplicate = projects.some((other) => other.id !== p.id && projectName(other.name) === name);
          return (
            <DropdownMenuItem
              key={p.id}
              disabled={!p.latestProfileId}
              onSelect={() => choose(p.id)}
              title={p.latestProfileId ? name : "Project not ready"}
              className="gap-3 rounded-lg p-2.5 data-[selected=true]:bg-accent"
              data-selected={selected === p.id}
            >
              <Folder className="fill-sky-400/25 text-sky-600! dark:text-sky-400!" />
              <span className="min-w-0 truncate">
                {name}
                {duplicate && (
                  <span className="block truncate text-xs text-muted-foreground">
                    {p.kind === "app" ? projectSource(p) : `${p.repo.split("/")[0]} · ${p.branch}`}
                  </span>
                )}
              </span>
              {selected === p.id && <Check className="ml-auto" />}
            </DropdownMenuItem>
          );
        })}
        {!projects.length && (
          <p className="px-2 py-3 text-sm text-muted-foreground">
            {isError ? "Couldn’t load projects" : isFetching ? "Loading projects…" : "No projects yet"}
          </p>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
