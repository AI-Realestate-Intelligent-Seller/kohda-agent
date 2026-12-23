import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { MoreHorizontal, X } from "lucide-react";

import { errorMessage } from "@/api/errors";
import type { InviteRole, Member, Workspace } from "@/api/types";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { useMeQuery } from "@/features/auth/authApi";
import { InviteForm } from "@/features/invites/InviteForm";
import { initials, shortDate } from "@/lib/format";
import {
  useCancelInviteMutation,
  useChangeRoleMutation,
  useInvitesQuery,
  useMembersQuery,
  useRemoveMemberMutation,
} from "@/features/workspaces/workspacesApi";

type Removing = { member: Member; leaving: boolean } | null;

/** Who is in the workspace, their roles, invites still open, and inviting more people. */
export function MembersCard({ workspace }: { workspace: Workspace }) {
  const me = useMeQuery().data?.user;
  const navigate = useNavigate();
  const manager = workspace.role === "owner" || workspace.role === "admin";
  const members = useMembersQuery(workspace.id);
  const invites = useInvitesQuery(workspace.id, { skip: !manager });
  const [changeRole] = useChangeRoleMutation();
  const [remove, removeState] = useRemoveMemberMutation();
  const [cancelInvite] = useCancelInviteMutation();
  const [removing, setRemoving] = useState<Removing>(null);

  const setRole = async (m: Member, role: InviteRole) => {
    try {
      await changeRole({ id: workspace.id, userId: m.id, role }).unwrap();
      toast.success(`${m.name} is now ${role === "admin" ? "an admin" : "a member"}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const confirmRemove = async () => {
    if (!removing) return;
    const { member, leaving } = removing;
    try {
      await remove({ id: workspace.id, userId: member.id, leaving }).unwrap();
      setRemoving(null);
      if (leaving) {
        toast.success(`You left ${workspace.name}`);
        void navigate("/", { replace: true });
      } else {
        toast.success(`${member.name} was removed`);
      }
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const cancel = async (inviteId: string, email: string) => {
    try {
      await cancelInvite({ id: workspace.id, inviteId }).unwrap();
      toast.success(`Invite to ${email} cancelled`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const canRemove = (m: Member) =>
    m.role !== "owner" &&
    m.id !== me?.id &&
    (workspace.role === "owner" || (workspace.role === "admin" && m.role === "member"));

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Members</CardTitle>
        <CardDescription>
          {manager
            ? "Invite people by email. They sign in with that address to join."
            : "Everyone who can use Kohda in this workspace."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {manager && <InviteForm workspace={workspace} />}

        {members.isLoading ? (
          <Skeleton className="h-10 w-full" />
        ) : (
          <ul className="divide-y" aria-label="Members">
            {members.data?.map((m) => {
              const self = m.id === me?.id;
              const menu =
                workspace.role === "owner"
                  ? m.role !== "owner"
                  : canRemove(m) || (self && m.role !== "owner");
              return (
                <li key={m.id} className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0">
                  <Avatar className="size-8">
                    {m.avatarUrl && <AvatarImage src={m.avatarUrl} alt="" />}
                    <AvatarFallback className="text-xs">{initials(m.name)}</AvatarFallback>
                  </Avatar>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">
                      {m.name}
                      {self && <span className="font-normal text-muted-foreground"> (you)</span>}
                    </p>
                    <p className="truncate text-xs text-muted-foreground">{m.email}</p>
                  </div>
                  <Badge variant={m.role === "member" ? "outline" : "secondary"} className="capitalize">
                    {m.role}
                  </Badge>
                  {menu ? (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          size="icon"
                          variant="ghost"
                          className="size-8"
                          aria-label={`Options for ${m.name}`}
                        >
                          <MoreHorizontal />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        {workspace.role === "owner" && m.role !== "owner" && (
                          <DropdownMenuItem
                            onSelect={() => setRole(m, m.role === "admin" ? "member" : "admin")}
                          >
                            {m.role === "admin" ? "Make member" : "Make admin"}
                          </DropdownMenuItem>
                        )}
                        {workspace.role === "owner" && canRemove(m) && <DropdownMenuSeparator />}
                        {canRemove(m) && (
                          <DropdownMenuItem
                            variant="destructive"
                            onSelect={() => setRemoving({ member: m, leaving: false })}
                          >
                            Remove from workspace
                          </DropdownMenuItem>
                        )}
                        {self && m.role !== "owner" && (
                          <DropdownMenuItem
                            variant="destructive"
                            onSelect={() => setRemoving({ member: m, leaving: true })}
                          >
                            Leave workspace
                          </DropdownMenuItem>
                        )}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  ) : (
                    <span className="size-8" aria-hidden />
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {manager && !!invites.data?.length && (
          <>
            <Separator />
            <div className="space-y-2">
              <p className="text-sm font-medium">Waiting to join</p>
              <ul className="divide-y" aria-label="Open invites">
                {invites.data.map((i) => (
                  <li key={i.id} className="flex items-center gap-3 py-2">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm">{i.email}</p>
                      <p className="truncate text-xs text-muted-foreground">
                        {i.role === "admin" ? "Admin" : "Member"} · invited
                        {i.invitedBy ? ` by ${i.invitedBy}` : ""} · link works until {shortDate(i.expiresAt)}
                      </p>
                    </div>
                    <Button
                      size="icon"
                      variant="ghost"
                      className="size-8"
                      aria-label={`Cancel invite to ${i.email}`}
                      onClick={() => cancel(i.id, i.email)}
                    >
                      <X />
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}
      </CardContent>

      <ConfirmDialog
        open={!!removing}
        onOpenChange={(open) => !open && setRemoving(null)}
        busy={removeState.isLoading}
        onConfirm={confirmRemove}
        title={removing?.leaving ? `Leave ${workspace.name}?` : `Remove ${removing?.member.name ?? ""}?`}
        description={
          removing?.leaving
            ? "You'll lose access to its chats and files. Someone will need to invite you again to come back."
            : "They'll lose access to this workspace's chats and files. You can invite them again later."
        }
        confirmLabel={removing?.leaving ? "Leave" : "Remove"}
      />
    </Card>
  );
}
