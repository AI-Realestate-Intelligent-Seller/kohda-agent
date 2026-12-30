import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { inPanel } from "@/lib/panel";
import { Textarea } from "@/components/ui/textarea";
import {
  LIMITS,
  useCreateAgentMutation,
  useEditAgentMutation,
  type Agent,
  type AgentDraft,
  type AgentList,
} from "@/features/agents/agentsApi";

type Props = { workspaceId: string; tools: AgentList["tools"]; agent?: Agent; onClose: () => void };

/** Writing an agent by hand: a new one, or a change to one (saved as its next version). */
export function AgentForm({ workspaceId, tools, agent, onClose }: Props) {
  const [draft, setDraft] = useState<AgentDraft>({
    name: agent?.name ?? "",
    useFor: agent?.useFor ?? "",
    instructions: agent?.instructions ?? "",
    tools: agent?.tools ?? [],
  });
  const [version] = useState(agent?.version ?? 0); // the one this form started from: a newer one refuses the save
  const [create, creating] = useCreateAgentMutation();
  const [edit, editing] = useEditAgentMutation();
  const busy = creating.isLoading || editing.isLoading;
  const set = (change: Partial<AgentDraft>) => setDraft((d) => ({ ...d, ...change }));

  const save = async (event: FormEvent) => {
    event.preventDefault();
    try {
      if (agent) await edit({ workspaceId, agentId: agent.id, draft, version }).unwrap();
      else await create({ workspaceId, draft }).unwrap();
      toast.success(agent ? "Agent saved" : `${draft.name.trim()} is ready`);
      onClose();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{agent ? `Edit ${agent.name}` : "New agent"}</DialogTitle>
          <DialogDescription>
            {inPanel() && !agent
              ? "Everyone in the app can use it. You can turn it off later."
              : agent?.shared && inPanel()
                ? "Everyone in the app uses this agent. The old version is kept."
                : agent?.shared
                  ? "Everyone in the workspace uses this agent. The old version is kept."
                  : agent
                    ? "The old version is kept."
                    : "Only you can use it until it's shared."}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="agent-name">Name</Label>
            <Input
              id="agent-name"
              required
              maxLength={LIMITS.name}
              value={draft.name}
              onChange={(e) => set({ name: e.target.value })}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="agent-use">Use for</Label>
            <Input
              id="agent-use"
              required
              maxLength={LIMITS.useFor}
              placeholder="Blog posts and captions"
              value={draft.useFor}
              onChange={(e) => set({ useFor: e.target.value })}
            />
            <p className="text-xs text-muted-foreground">
              In a normal chat, Kohda picks the agent when a request fits this line.
            </p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="agent-instructions">Instructions</Label>
            <Textarea
              id="agent-instructions"
              required
              rows={10}
              maxLength={LIMITS.instructions}
              value={draft.instructions}
              onChange={(e) => set({ instructions: e.target.value })}
            />
            <p className="text-xs text-muted-foreground">
              How it should work: steps, tone, format, what to ask. Don't put passwords or keys here.
            </p>
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Can use</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {tools.map((t) => (
                <label key={t.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="size-4 accent-primary"
                    checked={draft.tools.includes(t.id)}
                    onChange={(e) =>
                      set({
                        tools: e.target.checked
                          ? [...draft.tools, t.id]
                          : draft.tools.filter((x) => x !== t.id),
                      })
                    }
                  />
                  {t.label}
                </label>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">
              {inPanel() && "It can always use this app, as the person who asks. "}Apps are each person's own
              connected ones. Changes still need Confirm.
            </p>
          </fieldset>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={busy}>
              {agent ? "Save" : "Create agent"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
