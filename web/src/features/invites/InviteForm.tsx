import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { Copy, Send } from "lucide-react";

import { errorMessage } from "@/api/errors";
import type { Workspace } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { inviteSchema, type InviteValues } from "@/features/invites/inviteSchema";
import { useInviteMutation } from "@/features/workspaces/workspacesApi";

/** Invite by email. Owners can invite admins; admins invite members. */
export function InviteForm({ workspace }: { workspace: Workspace }) {
  const [invite, state] = useInviteMutation();
  const [link, setLink] = useState<string | null>(null);
  const form = useForm<InviteValues>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: "", role: "member" },
  });
  const error = form.formState.errors.email?.message;
  const owner = workspace.role === "owner";

  const onSubmit = async (values: InviteValues) => {
    try {
      const made = await invite({ id: workspace.id, ...values }).unwrap();
      form.reset({ email: "", role: values.role });
      if (made.emailed) {
        setLink(null);
        toast.success(`Invite sent to ${made.invite.email}`);
      } else {
        setLink(made.link);
        toast.message("Email is off, so copy the invite link and send it yourself.");
      }
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const copy = async () => {
    if (!link) return;
    await navigator.clipboard.writeText(link);
    toast.success("Invite link copied");
  };

  return (
    <div className="space-y-3">
      <form
        onSubmit={form.handleSubmit(onSubmit)}
        className="flex flex-col gap-2 sm:flex-row sm:items-start"
        noValidate
      >
        <div className="min-w-0 flex-1 space-y-1">
          <Label htmlFor="invite-email" className="sr-only">
            Email address
          </Label>
          <Input
            id="invite-email"
            type="email"
            placeholder="name@company.com"
            autoComplete="off"
            aria-invalid={!!error}
            aria-describedby={error ? "invite-email-error" : undefined}
            {...form.register("email")}
          />
          {error && (
            <p id="invite-email-error" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </div>
        {owner && (
          <>
            <Label htmlFor="invite-role" className="sr-only">
              Role
            </Label>
            <select
              id="invite-role"
              className="h-9 rounded-md border border-input bg-transparent px-2 text-sm shadow-xs focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              {...form.register("role")}
            >
              <option value="member">Member</option>
              <option value="admin">Admin</option>
            </select>
          </>
        )}
        <Button type="submit" disabled={state.isLoading}>
          <Send />
          {state.isLoading ? "Sending…" : "Invite"}
        </Button>
      </form>
      {link && (
        <div className="flex items-center gap-2 rounded-md border bg-muted/40 p-2">
          <code className="min-w-0 flex-1 truncate text-xs" title={link}>
            {link}
          </code>
          <Button size="sm" variant="outline" onClick={copy}>
            <Copy />
            Copy
          </Button>
        </div>
      )}
    </div>
  );
}
