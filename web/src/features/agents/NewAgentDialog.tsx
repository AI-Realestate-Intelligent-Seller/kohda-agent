import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

type Props = { busy: boolean; onDescribe: (what: string) => void; onByHand: () => void; onClose: () => void };

/** Say what the agent should do: a new chat writes it and shows it for a Confirm. Or fill in the form. */
export function NewAgentDialog({ busy, onDescribe, onByHand, onClose }: Props) {
  const [what, setWhat] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (what.trim()) onDescribe(what.trim());
  };
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>New agent</DialogTitle>
          <DialogDescription>Kohda writes it in a new chat and shows it to you first.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="agent-what">What should it do?</Label>
            <Textarea
              id="agent-what"
              rows={4}
              maxLength={3500}
              autoFocus
              placeholder="Write our blog posts and captions in a friendly tone"
              value={what}
              onChange={(e) => setWhat(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onByHand}>
              Write it myself
            </Button>
            <Button type="submit" disabled={busy || !what.trim()}>
              Ask Kohda
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
