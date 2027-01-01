import { Bot, History, MoreHorizontal, Pencil, Plus, Trash2, Users } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { AgentForm } from "@/features/agents/AgentForm";
import {
  useAddReadyAgentMutation,
  useAgentsQuery,
  useDeleteAgentMutation,
  useShareAgentMutation,
  type Agent,
  type AgentList,
} from "@/features/agents/agentsApi";
import { NewAgentDialog } from "@/features/agents/NewAgentDialog";
import { VersionsDialog } from "@/features/agents/VersionsDialog";
import { newChatPath, useAsk } from "@/features/chat/useAsk";
import { inPanel } from "@/lib/panel";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

type Open = { what: "new" | "form" } | { what: "edit" | "versions" | "delete"; agent: Agent } | null;

const GRID = "grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-4";

/** Every agent the person can use, and where they are managed: use, edit, versions, share, delete. In an app's chat panel:
 * that app's AI agents. Its admins manage them; an agent is on for everyone, or off for all but the admins. */
export function AgentsPage() {
  const workspace = useCurrentWorkspace();
  const { data, isLoading, error } = useAgentsQuery(workspace.id, { refetchOnMountOrArgChange: true });
  const { ask, answering } = useAsk(workspace.id, null);
  const [open, setOpen] = useState<Open>(null);
  const inApp = inPanel();
  const manage = !inApp || data?.canManage === true;
  const [addReady, adding] = useAddReadyAgentMutation();
  const [share] = useShareAgentMutation();
  const [remove, removing] = useDeleteAgentMutation();
  const close = () => setOpen(null);
  const labels = new Map(data?.tools.map((t) => [t.id, t.label]));

  const run = async (work: Promise<unknown>, done: string) => {
    try {
      await work;
      toast.success(done);
      return true;
    } catch (e) {
      toast.error(errorMessage(e));
      return false;
    }
  };

  const card = (a: Agent) => (
    <li key={a.id} className="flex min-w-0 flex-col rounded-2xl border bg-card p-5 shadow-sm">
      <div className="flex items-start gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary">
          <Bot className="size-4.5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="truncate font-semibold tracking-tight">{a.name}</h3>
          {!a.mine && a.creator && (
            <p className="truncate text-xs text-muted-foreground">Made by {a.creator}</p>
          )}
        </div>
        {(a.canEdit || a.canShare) && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={`Manage ${a.name}`} className="-mt-1 -mr-2">
                <MoreHorizontal className="size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {a.canEdit && (
                <DropdownMenuItem onSelect={() => setOpen({ what: "edit", agent: a })}>
                  <Pencil /> Edit
                </DropdownMenuItem>
              )}
              {a.canEdit && (
                <DropdownMenuItem onSelect={() => setOpen({ what: "versions", agent: a })}>
                  <History /> Versions
                </DropdownMenuItem>
              )}
              {a.canShare && (
                <DropdownMenuItem
                  onSelect={() =>
                    void run(
                      share({ workspaceId: workspace.id, agentId: a.id, shared: !a.shared }).unwrap(),
                      !a.shared
                        ? `Everyone here can use ${a.name}`
                        : inApp
                          ? `${a.name} is off for everyone except admins`
                          : `${a.name} is private again`,
                    )
                  }
                >
                  <Users />{" "}
                  {inApp
                    ? a.shared
                      ? "Turn off for everyone"
                      : "Turn on for everyone"
                    : a.shared
                      ? "Stop sharing"
                      : "Share with the workspace"}
                </DropdownMenuItem>
              )}
              {a.canEdit && (
                <DropdownMenuItem
                  variant="destructive"
                  onSelect={() => setOpen({ what: "delete", agent: a })}
                >
                  <Trash2 /> Delete
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      <p className="mt-3 line-clamp-3 text-sm text-muted-foreground">{a.useFor}</p>
      <div className="mt-3 flex flex-wrap gap-1.5">
        {a.tools.map((t) => (
          <Badge key={t} variant="secondary">
            {labels.get(t) ?? t}
          </Badge>
        ))}
      </div>
      <div className="mt-auto pt-4">
        <Button asChild size="sm" className="w-full">
          <Link to={newChatPath(workspace.id, { agentId: a.id })}>Use in a new chat</Link>
        </Button>
      </div>
    </li>
  );
  const section = (title: string, list: Agent[], none: string) => (
    <section aria-label={title} className="space-y-3">
      <h2 className="text-sm font-medium text-muted-foreground">{title}</h2>
      {list.length ? (
        <ul className={GRID}>{list.map(card)}</ul>
      ) : (
        <p className="rounded-xl border border-dashed p-5 text-sm text-muted-foreground">{none}</p>
      )}
    </section>
  );

  const ready = (title: string, list: AgentList["ready"]) =>
    list.length > 0 && (
      <section aria-label={title} className="space-y-3">
        <h2 className="text-sm font-medium text-muted-foreground">{title}</h2>
        <ul className={GRID}>
          {list.map((r) => (
            <li key={r.key} className="flex flex-col rounded-2xl border border-dashed p-5">
              <h3 className="font-semibold tracking-tight">{r.name}</h3>
              <p className="mt-1 mb-4 text-sm text-muted-foreground">{r.useFor}</p>
              <Button
                size="sm"
                variant="outline"
                className="mt-auto"
                disabled={adding.isLoading}
                aria-label={`Add ${r.name}`}
                onClick={() =>
                  void run(
                    addReady({ workspaceId: workspace.id, key: r.key }).unwrap(),
                    inApp ? `${r.name} is on for everyone` : `${r.name} is added to your agents`,
                  )
                }
              >
                <Plus className="size-4" /> Add
              </Button>
            </li>
          ))}
        </ul>
      </section>
    );

  return (
    <div className="relative h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-8 px-4 py-10">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">{inApp ? "AI agents" : "Agents"}</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Kohda, set up for one job. Use one in a new chat, or let Kohda pick it when it fits.
              {inApp && manage && " Everyone can pick the ones that are on in their message box."}
            </p>
          </div>
          {data && manage && (
            <Button onClick={() => setOpen({ what: "new" })}>
              <Plus className="size-4" />
              New agent
            </Button>
          )}
        </div>

        {isLoading && (
          <div className={GRID}>
            <Skeleton className="h-48 rounded-2xl" />
            <Skeleton className="h-48 rounded-2xl" />
          </div>
        )}
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(error)}</AlertDescription>
          </Alert>
        )}

        {data && (
          <>
            {inApp ? (
              <>
                {section(
                  "On for everyone",
                  data.agents.filter((a) => a.shared),
                  manage ? "No AI agents yet. Make one, or add a ready-made one below." : "No AI agents yet.",
                )}
                {data.agents.some((a) => !a.shared) &&
                  section(
                    "Off: only admins see these",
                    data.agents.filter((a) => !a.shared),
                    "",
                  )}
                {ready(
                  "From your Kohda workspace",
                  data.ready.filter((r) => r.fromKohda),
                )}
              </>
            ) : (
              <>
                {section(
                  "Mine",
                  data.agents.filter((a) => !a.shared),
                  "No agents of your own yet. Make one, or add a ready-made one below.",
                )}
                {section(
                  "Shared with the workspace",
                  data.agents.filter((a) => a.shared),
                  "Nothing shared yet. An owner or admin can share an agent.",
                )}
              </>
            )}
            {ready(
              "Ready-made",
              data.ready.filter((r) => !r.fromKohda),
            )}
          </>
        )}
      </div>

      {open?.what === "new" && (
        <NewAgentDialog
          busy={answering}
          onDescribe={(what) => ask(`Make me an ${inApp ? "AI " : ""}agent: ${what}`)}
          onByHand={() => setOpen({ what: "form" })}
          onClose={close}
        />
      )}
      {(open?.what === "form" || open?.what === "edit") && (
        <AgentForm
          workspaceId={workspace.id}
          tools={data?.tools ?? []}
          agent={open.what === "edit" ? open.agent : undefined}
          onClose={close}
        />
      )}
      {open?.what === "versions" && (
        <VersionsDialog workspaceId={workspace.id} agent={open.agent} onClose={close} />
      )}
      {open?.what === "delete" && (
        <ConfirmDialog
          open
          title={`Delete ${open.agent.name}?`}
          description={
            open.agent.shared
              ? inApp
                ? "Everyone loses it. Chats with it stay readable, but can't go on."
                : "Everyone in the workspace loses it. Chats with it stay readable."
              : "Your chats with it stay readable, but can't go on."
          }
          confirmLabel="Delete"
          busy={removing.isLoading}
          onOpenChange={(v) => !v && close()}
          onConfirm={() =>
            void run(
              remove({ workspaceId: workspace.id, agentId: open.agent.id }).unwrap(),
              "Agent deleted",
            ).then((ok) => ok && close())
          }
        />
      )}
    </div>
  );
}
