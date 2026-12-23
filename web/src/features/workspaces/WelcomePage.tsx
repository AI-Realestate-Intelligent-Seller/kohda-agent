import { Navigate } from "react-router";

import { KohdaMark } from "@/components/common/KohdaMark";
import { useMeQuery } from "@/features/auth/authApi";
import { useCreateWorkspace } from "@/features/workspaces/useCreateWorkspace";
import { WorkspaceForm } from "@/features/workspaces/WorkspaceForm";

/** First visit: make a workspace (one per project or team). */
export function WelcomePage() {
  const { data } = useMeQuery();
  const { submit, busy } = useCreateWorkspace();
  if (data?.workspaces.length) return <Navigate to="/" replace />;
  const first = data?.user.name.split(" ")[0];
  return (
    <main className="flex min-h-full items-center justify-center p-6">
      <div className="w-full max-w-md">
        <KohdaMark className="mb-6 size-10 rounded-xl" />
        <h1 className="text-2xl font-semibold tracking-tight">Welcome{first ? `, ${first}` : ""}</h1>
        <p className="mt-2 mb-8 text-sm leading-relaxed text-muted-foreground">
          Start with a workspace: one for each project or team. Kohda keeps its chats, connections and what it
          learns about your project inside it.
        </p>
        <div className="rounded-xl border bg-card p-5 shadow-sm">
          <WorkspaceForm submitLabel="Create workspace" busy={busy} onSubmit={submit} />
        </div>
      </div>
    </main>
  );
}
