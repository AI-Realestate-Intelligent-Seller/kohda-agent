import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { errorMessage } from "@/api/errors";
import { CenteredCard } from "@/components/common/CenteredCard";
import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useConnectAppMutation } from "@/features/projects/projectsApi";
import type { ConnectApp } from "@/features/projects/types";
import { useCreateWorkspaceMutation, useWorkspacesQuery } from "@/features/workspaces/workspacesApi";

const NEW = "new";

/** The app's request, from the address its server sent the person to; null when something is missing or doesn't fit. */
function requestFrom(params: URLSearchParams): (ConnectApp & { host: string }) | null {
  const get = (key: string) => params.get(key)?.trim() ?? "";
  const [name, callback, state, challenge] = [get("name"), get("callback"), get("state"), get("challenge")];
  try {
    const app = new URL(get("app"));
    if (!/^https?:$/.test(app.protocol) || new URL(callback).origin !== app.origin) return null;
    if (!name || !state || !/^[0-9a-f]{64}$/.test(challenge)) return null;
    return { name: name.slice(0, 80), appUrl: app.origin, callback, state, challenge, host: app.host };
  } catch {
    return null;
  }
}

/** /connect-app: an app's admin approves connecting it to a workspace, then goes back to the app. */
export function ConnectAppPage() {
  const [params] = useSearchParams();
  const request = requestFrom(params);
  const workspaces = useWorkspacesQuery();
  const mine = (workspaces.data ?? []).filter((w) => w.role !== "member");
  const [picked, setPicked] = useState<string | null>(null);
  const [name, setName] = useState(request?.name ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [create] = useCreateWorkspaceMutation();
  const [connect] = useConnectAppMutation();

  if (!request)
    return (
      <CenteredCard title="This link can't be used">
        <p className="text-sm text-muted-foreground">
          It's missing something. Go back to the app and start connecting again.
        </p>
        <Button asChild variant="outline" className="w-full">
          <Link to="/">Go to Kohda</Link>
        </Button>
      </CenteredCard>
    );
  if (workspaces.isLoading) return <FullPageSpinner label="Loading your workspaces" />;

  const chosen = picked ?? mine[0]?.id ?? NEW;
  const { host, ...body } = request;

  const onConnect = async () => {
    setProblem(null);
    setLeaving(true);
    try {
      let workspaceId = chosen;
      if (chosen === NEW) {
        workspaceId = (await create({ name: name.trim() }).unwrap()).id;
        setPicked(workspaceId); // trying again must not make a second one
      }
      const { redirect } = await connect({ workspaceId, body }).unwrap();
      window.location.assign(redirect);
    } catch (e) {
      setProblem(errorMessage(e));
      setLeaving(false);
    }
  };
  const onCancel = () => {
    setLeaving(true);
    window.location.assign(
      `${request.callback}?${new URLSearchParams({ error: "cancelled", state: request.state })}`,
    );
  };

  return (
    <CenteredCard title={`Connect ${request.name}`}>
      <p className="text-sm text-muted-foreground">
        <span className="font-medium text-foreground">{request.name}</span> at{" "}
        <span className="font-medium break-all text-foreground">{host}</span> wants to use Kohda as its
        assistant.
      </p>
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
        <li>
          It sends Kohda its skills: what it does and which actions the chat may use. You review them next.
        </li>
        <li>Its people chat with Kohda inside the app. Their chats count toward this workspace's use.</li>
        <li>Kohda never gets anyone's password or sign-in for the app.</li>
      </ul>
      {workspaces.error && (
        <Alert variant="destructive">
          <AlertDescription>{errorMessage(workspaces.error)}</AlertDescription>
        </Alert>
      )}
      <div className="space-y-1.5">
        <Label htmlFor="connect-workspace">Workspace</Label>
        <select
          id="connect-workspace"
          className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm shadow-xs focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          value={chosen}
          disabled={leaving}
          onChange={(e) => setPicked(e.target.value)}
        >
          {mine.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
          <option value={NEW}>A new workspace…</option>
        </select>
        {!mine.length && !!workspaces.data?.length && (
          <p className="text-xs text-muted-foreground">
            Only a workspace's owner or admins can connect an app, so you need a new one.
          </p>
        )}
      </div>
      {chosen === NEW && (
        <div className="space-y-1.5">
          <Label htmlFor="connect-name">Its name</Label>
          <Input
            id="connect-name"
            value={name}
            maxLength={80}
            disabled={leaving}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
      )}
      {problem && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}
      <div className="space-y-2">
        <Button
          size="lg"
          className="w-full"
          disabled={leaving || !!workspaces.error || (chosen === NEW && !name.trim())}
          onClick={() => void onConnect()}
        >
          {leaving ? "Connecting…" : `Connect ${request.name}`}
        </Button>
        <Button size="lg" variant="ghost" className="w-full" disabled={leaving} onClick={onCancel}>
          Cancel
        </Button>
      </div>
      <p className="text-center text-xs text-muted-foreground">
        Only connect if you came here from {host} yourself.
      </p>
    </CenteredCard>
  );
}
