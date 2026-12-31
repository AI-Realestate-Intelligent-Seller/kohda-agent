import { Copy, Database, Loader2 } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { CollapsibleCard } from "@/components/common/CollapsibleCard";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { connectUrl } from "@/features/connections/connectionsApi";
import {
  type HostedService,
  type ProjectDatabase,
  useAllowDatabaseChangesMutation,
  useConnectDatabaseMutation,
  useConnectHostedMutation,
  useConnectThroughAppMutation,
  useDisconnectDatabaseMutation,
  useProjectDatabaseQuery,
} from "@/features/database/databaseApi";

type Props = { workspaceId: string; projectId: string };

const LIMITED_LOGIN = `create role kohda login password 'choose-a-long-password';
grant usage on schema public to kohda;
grant select, insert, update, delete on all tables in schema public to kohda;
grant usage on all sequences in schema public to kohda;
-- keep tables with passwords or sign-in sessions out of reach, for example:
-- revoke all on public.sessions from kohda;`;

/** Project › Database: connect the app's own database, so owners and admins can ask about its data and change it. */
export function DatabaseCard(props: Props) {
  const [params] = useSearchParams();
  const [back] = useState(() => params.has("database")); // from signing in to Supabase or Firebase: go on with it
  const [every, setEvery] = useState(0);
  const { data, error } = useProjectDatabaseQuery(props, { pollingInterval: every });
  const state = data?.database ? undefined : data?.auto?.state;
  const wanted = state === "waiting" ? 10_000 : state === "building" ? 30_000 : 0;
  if (every !== wanted) setEvery(wanted);
  const [replacing, setReplacing] = useState(false);
  if (error)
    return (
      <Alert variant="destructive">
        <AlertDescription>{errorMessage(error)}</AlertDescription>
      </Alert>
    );
  if (!data) return null;
  return (
    <CollapsibleCard
      title="Database"
      defaultOpen={back}
      hint={
        data.database
          ? `Connected to ${data.database.name}`
          : state === "building" || state === "waiting"
            ? "Connecting"
            : "Not connected"
      }
    >
      <div className="space-y-5 text-sm">
        <p className="text-muted-foreground">
          Ask about this app's live data in the project's chat or in the app's own chat. Only this workspace's
          owner and admins can. Reads run at once. Each change shows its SQL and row count, and waits for
          Confirm.
        </p>
        {data.database && !replacing ? (
          <Connected {...props} database={data.database} onReplace={() => setReplacing(true)} />
        ) : (
          <>
            {!replacing && data.canAuto && <Automatic {...props} auto={data.auto} />}
            {!replacing && <Hosted {...props} services={data.services} />}
            <details open={replacing || !data.canAuto || undefined} className="rounded-md border p-3">
              <summary className="cursor-pointer font-medium">
                Advanced: use a connection string (PostgreSQL)
              </summary>
              <div className="mt-3">
                <ConnectForm
                  {...props}
                  allowChanges={data.database?.allowChanges ?? true}
                  onDone={() => setReplacing(false)}
                  onBack={replacing ? () => setReplacing(false) : undefined}
                />
              </div>
            </details>
          </>
        )}
        {!!data.changes.length && <Changes changes={data.changes} />}
      </div>
    </CollapsibleCard>
  );
}

const STEP: Record<string, string> = {
  planning: "reading your app",
  plan_ready: "waiting for you to start the build",
  building: "making the change",
  ready: "ready for you to check and approve",
};

/** No connection string: Kohda adds a locked route to the app and reaches the data through it. */
function Automatic({ workspaceId, projectId, auto }: Props & { auto: ProjectDatabase["auto"] }) {
  const [connect, state] = useConnectThroughAppMutation();
  const [address, setAddress] = useState("");
  const start = async (where?: string) => {
    try {
      const done = await connect({ workspaceId, projectId, address: where }).unwrap();
      if (done.database) toast.success(`Connected to ${done.database.name}`);
      else if (done.auto?.state === "building" && done.auto.task)
        toast.success(`Kohda started task #${done.auto.task.number} in the Coding desk`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  if (auto?.state === "building" && auto.task)
    return (
      <p role="status" className="rounded-md border p-3 text-muted-foreground">
        Kohda is setting this up in your app (task #{auto.task.number},{" "}
        {STEP[auto.task.status] ?? auto.task.status}). Approve the change in the Coding desk above. Kohda then
        connects by itself.
      </p>
    );
  if (auto?.state === "waiting")
    return (
      <div className="space-y-3 rounded-md border p-3">
        <p role="status" className="flex items-center gap-2 font-medium">
          <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden /> Waiting for the change to be live
        </p>
        <p className="text-muted-foreground">
          Kohda connects by itself once your app is updated, usually within minutes.
          {auto.error && ` The last try: ${auto.error}`}
        </p>
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void start(address.trim());
          }}
        >
          <div className="min-w-0 flex-1 space-y-1.5">
            <Label htmlFor="app-address">Your app's web address, if this takes long</Label>
            <Input
              id="app-address"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="https://app.example.com"
            />
          </div>
          <Button type="submit" size="sm" variant="outline" disabled={state.isLoading}>
            {state.isLoading && <Loader2 className="size-4 animate-spin" />} Try now
          </Button>
        </form>
      </div>
    );
  return (
    <div className="space-y-2 rounded-md border p-3">
      <p className="text-muted-foreground">
        One click, nothing to paste. Kohda adds a small locked part to your app and reads the data through it.
        You approve the change first. Works with PostgreSQL, MySQL, MariaDB, SQLite, SQL Server, MongoDB and
        Firestore.
      </p>
      {auto?.error && <p role="alert">{auto.error}</p>}
      {auto?.state === "failed" && <p role="alert">The last try stopped before it was finished.</p>}
      <Button size="sm" disabled={state.isLoading} onClick={() => void start()}>
        {state.isLoading && <Loader2 className="size-4 animate-spin" />} Connect automatically
      </Button>
    </div>
  );
}

const SERVICE: Record<HostedService, string> = { supabase: "Supabase", firebase: "Firebase" };

/** An app with no server of its own: its owner signs in to Supabase or Firebase instead. */
function Hosted({ workspaceId, projectId, services }: Props & { services: ProjectDatabase["services"] }) {
  const [connect, state] = useConnectHostedMutation();
  const [params, setParams] = useSearchParams();
  const [choices, setChoices] = useState<{ service: HostedService; list: { id: string; name: string }[] }>();
  const start = async (service: HostedService, project?: string) => {
    try {
      const got = await connect({ workspaceId, projectId, service, project }).unwrap();
      if (got.choices) setChoices({ service, list: got.choices });
      else if (got.connect)
        window.location.assign(
          connectUrl(service, workspaceId, `/w/${workspaceId}/projects/${projectId}?database=${service}`),
        );
      else if (got.database) toast.success(`Connected to ${got.database.name}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  // Back from signing in there: carry on where the person was.
  const back = services.find((s) => s.name === params.get("database"))?.name;
  const carriedOn = useRef(false);
  useEffect(() => {
    if (!back || carriedOn.current) return;
    carriedOn.current = true;
    const failed = params.get("connect_error");
    setParams((p) => {
      p.delete("database");
      p.delete("connect_error");
      return p;
    });
    if (failed) toast.error(failed);
    else void Promise.resolve().then(() => start(back));
  });
  const shown = services.filter((s) => s.available || s.used);
  if (!shown.length) return null;
  return (
    <div className="space-y-2 rounded-md border p-3">
      <p className="text-muted-foreground">
        No server of its own? If your app's pages talk to Supabase or Firebase directly, sign in there and
        Kohda connects. Kohda then uses your sign-in for this project's data only.
      </p>
      <div className="flex flex-wrap gap-2">
        {shown.map((s) => (
          <Button
            key={s.name}
            size="sm"
            variant="outline"
            disabled={!s.available || state.isLoading}
            onClick={() => void start(s.name)}
          >
            {s.available ? `Connect ${SERVICE[s.name]}` : `${SERVICE[s.name]}: not set up on this Kohda yet`}
          </Button>
        ))}
      </div>
      {choices && (
        <div className="space-y-1.5" role="group" aria-label={`Your ${SERVICE[choices.service]} projects`}>
          <p>Which project is this app's?</p>
          <div className="flex flex-wrap gap-2">
            {choices.list.map((p) => (
              <Button
                key={p.id}
                size="sm"
                variant="secondary"
                disabled={state.isLoading}
                onClick={() => void start(choices.service, p.id)}
              >
                {p.name || p.id}
              </Button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ConnectForm({
  workspaceId,
  projectId,
  allowChanges: before,
  onDone,
  onBack,
}: Props & { allowChanges: boolean; onDone: () => void; onBack?: () => void }) {
  const [secret, setSecret] = useState("");
  const [allowChanges, setAllowChanges] = useState(before);
  const [connect, state] = useConnectDatabaseMutation();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const done = await connect({ workspaceId, projectId, secret, allowChanges }).unwrap();
      toast.success(`Connected. Kohda can read ${done.tables} table${done.tables === 1 ? "" : "s"}.`);
      setSecret("");
      onDone();
    } catch {
      /* shown under the field */
    }
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <div className="space-y-1.5">
        <Label htmlFor="database-url">Connection string</Label>
        <Input
          id="database-url"
          type="password"
          autoComplete="off"
          spellCheck={false}
          placeholder="postgresql://user:password@host:5432/database"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          aria-describedby="database-url-help"
        />
        <p id="database-url-help" className="text-xs text-muted-foreground">
          Copy it from your database's host. On Supabase: Connect › Session pooler. It's kept encrypted and
          never shown again.
        </p>
        {state.error && (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(state.error)}
          </p>
        )}
      </div>
      <div className="flex items-center gap-2">
        <Switch id="database-changes" checked={allowChanges} onCheckedChange={setAllowChanges} />
        <Label htmlFor="database-changes">Kohda may change data, after Confirm</Label>
      </div>
      <details>
        <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
          Safer: make a login just for Kohda
        </summary>
        <p className="mt-2 text-muted-foreground">
          Run this in your database, then use that user name and password in the connection string. Kohda then
          can't reach more than you grant. It already hides columns that look like passwords, keys or tokens,
          but only the login is a hard limit. If your tables use row level security, this login also needs
          policies.
        </p>
        <div className="relative mt-2">
          <pre className="overflow-x-auto rounded-md bg-muted p-3 pr-12 text-xs">{LIMITED_LOGIN}</pre>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="absolute top-1 right-1"
            aria-label="Copy the SQL"
            onClick={() =>
              void navigator.clipboard.writeText(LIMITED_LOGIN).then(
                () => toast.success("Copied"),
                () => toast.error("Couldn't copy"),
              )
            }
          >
            <Copy className="size-4" />
          </Button>
        </div>
      </details>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={state.isLoading || secret.trim().length < 10}>
          {state.isLoading && <Loader2 className="size-4 animate-spin" />}
          {state.isLoading ? "Trying it…" : "Connect"}
        </Button>
        {onBack && (
          <Button type="button" size="sm" variant="ghost" onClick={onBack}>
            Back
          </Button>
        )}
      </div>
    </form>
  );
}

function Connected({
  workspaceId,
  projectId,
  database: db,
  onReplace,
}: Props & { database: NonNullable<ProjectDatabase["database"]>; onReplace: () => void }) {
  const [allow, allowing] = useAllowDatabaseChangesMutation();
  const [disconnect, leaving] = useDisconnectDatabaseMutation();
  const [asking, setAsking] = useState(false);
  const onAllow = (allowChanges: boolean) =>
    allow({ workspaceId, projectId, allowChanges })
      .unwrap()
      .catch((e: unknown) => toast.error(errorMessage(e)));
  const onDisconnect = async () => {
    try {
      await disconnect({ workspaceId, projectId }).unwrap();
      setAsking(false);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border p-3">
        <div className="flex min-w-0 items-center gap-3">
          <Database className="size-5 shrink-0 text-primary" aria-hidden />
          <div className="min-w-0">
            <p className="truncate font-medium">{db.name}</p>
            <p className="truncate text-xs text-muted-foreground">
              {db.viaApp
                ? `${db.engine} · through ${db.host}`
                : db.user
                  ? `${db.user} · ${db.host}:${db.port}`
                  : `${db.engine} · ${db.host}`}
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={onReplace}>
            Change
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setAsking(true)}>
            Disconnect
          </Button>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <Switch
          id="database-changes"
          checked={db.allowChanges}
          disabled={allowing.isLoading}
          onCheckedChange={(v) => void onAllow(v)}
        />
        <Label htmlFor="database-changes">Kohda may change data, after Confirm</Label>
      </div>
      <ConfirmDialog
        open={asking}
        title="Disconnect this database?"
        description="Kohda stops using this connection and can't read or change its data any more. The database itself isn't touched."
        confirmLabel="Disconnect"
        busy={leaving.isLoading}
        onConfirm={() => void onDisconnect()}
        onOpenChange={setAsking}
      />
    </div>
  );
}

function Changes({ changes }: { changes: ProjectDatabase["changes"] }) {
  return (
    <section>
      <h3 className="mb-1.5 font-medium">Changes Kohda made</h3>
      <ul className="divide-y rounded-md border">
        {changes.map((c, i) => (
          <li key={`${c.at}-${i}`}>
            <details className="px-3 py-2">
              <summary className="cursor-pointer">
                {c.summary}{" "}
                <span className="text-xs text-muted-foreground">
                  {c.rows.toLocaleString()} row{c.rows === 1 ? "" : "s"} · {c.by || "Someone"} ·{" "}
                  {new Date(c.at).toLocaleString()}
                </span>
              </summary>
              <pre className="mt-2 rounded-md bg-muted p-2.5 text-xs whitespace-pre-wrap">{c.sql}</pre>
            </details>
          </li>
        ))}
      </ul>
    </section>
  );
}
