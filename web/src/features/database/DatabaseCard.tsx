import { Copy, Database, Loader2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  type ProjectDatabase,
  useAllowDatabaseChangesMutation,
  useConnectDatabaseMutation,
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

/** Project › Database: connect the app's own Postgres, so owners and admins can ask about its data and change it. */
export function DatabaseCard(props: Props) {
  const { data, error } = useProjectDatabaseQuery(props);
  const [replacing, setReplacing] = useState(false);
  if (error)
    return (
      <Alert variant="destructive">
        <AlertDescription>{errorMessage(error)}</AlertDescription>
      </Alert>
    );
  if (!data) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Database</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5 text-sm">
        <p className="text-muted-foreground">
          Connect this app's Postgres database, then ask about its data in the project's chat or in the app's
          own chat. Only this workspace's owner and admins can. Reads run at once. Each change shows its SQL
          and row count, and waits for Confirm.
        </p>
        {data.database && !replacing ? (
          <Connected {...props} database={data.database} onReplace={() => setReplacing(true)} />
        ) : (
          <ConnectForm
            {...props}
            allowChanges={data.database?.allowChanges ?? true}
            onDone={() => setReplacing(false)}
            onBack={replacing ? () => setReplacing(false) : undefined}
          />
        )}
        {!!data.changes.length && <Changes changes={data.changes} />}
      </CardContent>
    </Card>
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
              {db.user} · {db.host}:{db.port}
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
        description="Kohda forgets how to connect and can't read or change its data any more. The database itself isn't touched."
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
