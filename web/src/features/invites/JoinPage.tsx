import type { ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { KohdaMark } from "@/components/common/KohdaMark";
import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMeQuery, useSignOutMutation } from "@/features/auth/authApi";
import { useAcceptInviteMutation, useInviteInfoQuery } from "@/features/workspaces/workspacesApi";
import { shortDate } from "@/lib/format";

/** /join/:token, the link in an invite email. Shows what it's for, then signs the person in and joins. */
export function JoinPage() {
  const { token = "" } = useParams();
  const navigate = useNavigate();
  const me = useMeQuery();
  const info = useInviteInfoQuery(token, { skip: !token });
  const [accept, accepting] = useAcceptInviteMutation();
  const [signOut, signingOut] = useSignOutMutation();

  if (info.isLoading || me.isLoading) return <FullPageSpinner label="Opening your invite" />;
  if (!info.data) {
    return (
      <Shell title="This invite can't be used">
        <Alert variant="destructive">
          <AlertDescription>{errorMessage(info.error)}</AlertDescription>
        </Alert>
        <Button asChild variant="outline" className="w-full">
          <Link to="/">Go to Kohda</Link>
        </Button>
      </Shell>
    );
  }

  const invite = info.data;
  const user = me.data?.user;
  const here = `/join/${encodeURIComponent(token)}`;
  const rightEmail = !!user && user.email.toLowerCase() === invite.email.toLowerCase();

  const onAccept = async () => {
    try {
      const ws = await accept(token).unwrap();
      toast.success(`Welcome to ${ws.name}`);
      void navigate(`/w/${ws.id}`, { replace: true });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <Shell title={`Join ${invite.workspaceName}`}>
      <p className="text-center text-sm text-muted-foreground">
        {invite.invitedBy ?? "Someone"} invited{" "}
        <span className="font-medium text-foreground">{invite.email}</span> to join as{" "}
        {invite.role === "admin" ? "an admin" : "a member"}. The link works until{" "}
        {shortDate(invite.expiresAt)}.
      </p>
      {!user ? (
        <div className="space-y-2">
          <Button asChild size="lg" className="w-full">
            <Link to={`/sign-up?${new URLSearchParams({ next: here, email: invite.email })}`}>
              Create your account
            </Link>
          </Button>
          <Button asChild size="lg" variant="outline" className="w-full">
            <Link to={`/sign-in?${new URLSearchParams({ next: here })}`}>Sign in to accept</Link>
          </Button>
        </div>
      ) : rightEmail ? (
        <Button size="lg" className="w-full" onClick={onAccept} disabled={accepting.isLoading}>
          {accepting.isLoading ? "Joining…" : `Join ${invite.workspaceName}`}
        </Button>
      ) : (
        <>
          <Alert>
            <AlertDescription>
              You're signed in as {user.email}. This invite is for {invite.email}: sign in with that address
              to accept it.
            </AlertDescription>
          </Alert>
          <Button
            size="lg"
            variant="outline"
            className="w-full"
            disabled={signingOut.isLoading}
            onClick={async () => {
              await signOut()
                .unwrap()
                .catch(() => undefined);
              void navigate(`/sign-in?${new URLSearchParams({ next: here })}`, { replace: true });
            }}
          >
            Sign in with another account
          </Button>
        </>
      )}
    </Shell>
  );
}

function Shell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="relative flex min-h-full items-center justify-center overflow-hidden p-6">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60rem_40rem_at_50%_-10%,color-mix(in_oklch,var(--primary)_14%,transparent),transparent)]"
      />
      <div className="relative w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center gap-4 text-center">
          <KohdaMark className="size-11 rounded-xl" />
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        </div>
        <div className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">{children}</div>
      </div>
    </main>
  );
}
