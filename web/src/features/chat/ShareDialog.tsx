import { Copy, Loader2 } from "lucide-react";
import { useState } from "react";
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
import {
  type ShareWho,
  useChatShareQuery,
  useShareChatMutation,
  useUnshareChatMutation,
} from "@/features/chat/chatApi";
import { copyText } from "@/features/chat/copy";
import { inPanel } from "@/lib/panel";

const WHO: { value: ShareWho; label: string; hint: string }[] = [
  { value: "workspace", label: "People in this workspace", hint: "They sign in to Kohda to open it." },
  { value: "anyone", label: "Anyone with the link", hint: "No sign-in. Whoever gets the link can read it." },
];

type Props = { workspaceId: string; threadId: string; onClose: () => void };

/** A chat's share link: a read-only copy of the chat as it is now, for the workspace or for anyone with the link. */
export function ShareDialog({ workspaceId, threadId, onClose }: Props) {
  const chat = { workspaceId, threadId };
  const { data, isLoading, error } = useChatShareQuery(chat);
  const [save, saving] = useShareChatMutation();
  const [stop, stopping] = useUnshareChatMutation();
  const app = inPanel(); // an app's users have no Kohda sign-in: only a link works for them
  const [picked, setPicked] = useState<ShareWho>();
  const share = data?.share ?? null;
  const who = app ? "anyone" : (picked ?? share?.who ?? "workspace");
  const busy = saving.isLoading || stopping.isLoading;

  const onSave = async () => {
    try {
      const made = await save({ ...chat, who }).unwrap();
      if (made.share) await copyText(made.share.url, share ? "Link updated and copied" : "Link copied");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const onStop = async () => {
    try {
      await stop(chat).unwrap();
      toast.success("The link is off");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Share this chat</DialogTitle>
          <DialogDescription>
            The link shows a copy of the chat as it is now, with the files Kohda made. Files you attached are
            shown by name only. Later messages aren't included until you update the link.
          </DialogDescription>
        </DialogHeader>
        {isLoading ? (
          <Loader2 className="mx-auto size-5 animate-spin" aria-label="Loading" />
        ) : error ? (
          <p className="text-sm text-destructive">{errorMessage(error)}</p>
        ) : (
          <>
            <fieldset className="space-y-2" disabled={busy}>
              <legend className="sr-only">Who can open it</legend>
              {WHO.filter((w) => !app || w.value === "anyone").map((w) => (
                <label
                  key={w.value}
                  className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-checked:border-primary has-checked:bg-primary/5"
                >
                  <input
                    type="radio"
                    name="share-who"
                    className="mt-1 accent-primary"
                    checked={who === w.value}
                    onChange={() => setPicked(w.value)}
                  />
                  <span>
                    <span className="block text-sm font-medium">{w.label}</span>
                    <span className="block text-xs text-muted-foreground">{w.hint}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            {share && (
              <div className="space-y-1.5">
                <div className="flex gap-2">
                  <Input
                    readOnly
                    value={share.url}
                    aria-label="Share link"
                    onFocus={(e) => e.target.select()}
                  />
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label="Copy link"
                    onClick={() => void copyText(share.url, "Link copied")}
                  >
                    <Copy className="size-4" />
                  </Button>
                </div>
                <p className="text-xs text-muted-foreground">
                  Shows the chat as of {new Date(share.updatedAt).toLocaleString()}.
                </p>
              </div>
            )}
          </>
        )}
        <DialogFooter>
          {share && (
            <Button variant="ghost" className="text-destructive" onClick={onStop} disabled={busy}>
              Turn link off
            </Button>
          )}
          <Button onClick={onSave} disabled={busy || isLoading || !!error}>
            {saving.isLoading && <Loader2 className="size-4 animate-spin" aria-hidden />}
            {share ? "Update link" : "Create link"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
