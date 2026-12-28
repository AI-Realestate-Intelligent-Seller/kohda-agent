import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { Connection, Workspace } from "@/api/types";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { APP_ICONS } from "@/features/connections/AppIcons";
import {
  connectUrl,
  useConnectionsQuery,
  useConnectKeyMutation,
  useDisconnectMutation,
  useMakeDefaultMutation,
} from "@/features/connections/connectionsApi";

/**
 * The person's own connected apps in this workspace, each on its own: Gmail, Google Calendar, Google Drive, GitHub,
 * Follow Up Boss and Lofty (an API key), dotloop. Google's three can each have several accounts, one the default. The Hub's other apps are listed as coming soon.
 * `?connect=<app>` (a Connect button from the chat) opens that app's key form.
 */
export function ConnectionsCard({ workspace }: { workspace: Workspace }) {
  const list = useConnectionsQuery(workspace.id);
  const [disconnect, state] = useDisconnectMutation();
  const [leaving, setLeaving] = useState<{ app: Connection; account: string } | null>(null);
  const [makeDefault, choosing] = useMakeDefaultMutation();
  const [params, setParams] = useSearchParams();
  const [keyFor, setKeyFor] = useState<string | null>(params.get("connect"));
  const back = `/w/${workspace.id}/settings`;
  const apps = list.data?.filter((c) => c.kind !== "soon") ?? [];
  const soon = list.data?.filter((c) => c.kind === "soon") ?? [];

  useEffect(() => {
    if (!params.has("connect")) return;
    const rest = new URLSearchParams(params);
    rest.delete("connect");
    setParams(rest, { replace: true });
  }, [params, setParams]);

  const confirm = async () => {
    if (!leaving) return;
    try {
      await disconnect({
        id: workspace.id,
        provider: leaving.app.provider,
        account: leaving.account,
      }).unwrap();
      toast.success(`${leaving.app.label} disconnected`);
      setLeaving(null);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const prefer = async (app: Connection, account: string) => {
    try {
      await makeDefault({ id: workspace.id, provider: app.provider, account }).unwrap();
      toast.success(`Kohda now uses ${account} first for ${app.label}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Connections</CardTitle>
        <CardDescription>
          Your own accounts, for you in this workspace. Kohda reads them as you; adding an event, writing a
          draft or adding a lead waits for your Confirm. Gmail, Google Calendar and Google Drive can each have
          several accounts.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {list.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : list.isError ? (
          <p className="text-sm text-destructive">{errorMessage(list.error)}</p>
        ) : (
          <>
            <ul className="divide-y" aria-label="Apps">
              {apps.map((c) => (
                <li key={c.provider} className="py-3 first:pt-0 last:pb-0">
                  <div className="flex items-center gap-3">
                    <AppIcon app={c} />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{c.label}</p>
                      <p className="truncate text-xs text-muted-foreground">
                        {c.accounts.length > 1
                          ? `${c.accounts.length} accounts connected`
                          : c.account
                            ? `Connected as ${c.account}`
                            : c.what}
                      </p>
                    </div>
                    {c.account && c.several && c.available && (
                      <Button asChild variant="ghost" size="sm">
                        <a
                          href={connectUrl(c.provider, workspace.id, back)}
                          aria-label={`Add another ${c.label} account`}
                        >
                          Add account
                        </a>
                      </Button>
                    )}
                    {c.accounts.length > 1 ? null : c.account ? (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setLeaving({ app: c, account: c.account ?? "" })}
                      >
                        Disconnect
                      </Button>
                    ) : !c.available ? (
                      <span className="text-xs text-muted-foreground">Not set up on this Kohda</span>
                    ) : c.kind === "key" ? (
                      <Button
                        size="sm"
                        variant={keyFor === c.provider ? "outline" : "default"}
                        aria-expanded={keyFor === c.provider}
                        onClick={() => setKeyFor(keyFor === c.provider ? null : c.provider)}
                      >
                        {keyFor === c.provider ? "Cancel" : "Connect"}
                      </Button>
                    ) : (
                      <Button asChild size="sm">
                        <a href={connectUrl(c.provider, workspace.id, back)}>Connect</a>
                      </Button>
                    )}
                  </div>
                  {c.accounts.length > 1 && (
                    <ul className="mt-2 space-y-1 sm:pl-12" aria-label={`${c.label} accounts`}>
                      {c.accounts.map((a) => (
                        <li
                          key={a.account}
                          className="flex min-h-8 flex-wrap items-center justify-end gap-x-2"
                        >
                          <span className="min-w-0 basis-full truncate text-sm sm:flex-1" title={a.account}>
                            {a.account}
                          </span>
                          {a.default ? (
                            <Badge variant="secondary">Default</Badge>
                          ) : (
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={choosing.isLoading}
                              aria-label={`Make ${a.account} the default for ${c.label}`}
                              onClick={() => prefer(c, a.account)}
                            >
                              Make default
                            </Button>
                          )}
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={`Disconnect ${a.account} from ${c.label}`}
                            onClick={() => setLeaving({ app: c, account: a.account })}
                          >
                            Disconnect
                          </Button>
                        </li>
                      ))}
                    </ul>
                  )}
                  {keyFor === c.provider && c.kind === "key" && c.available && !c.account && (
                    <KeyForm app={c} workspaceId={workspace.id} onDone={() => setKeyFor(null)} />
                  )}
                </li>
              ))}
            </ul>
            {soon.length > 0 && (
              <section className="mt-6" aria-label="Coming soon">
                <h3 className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">
                  Coming soon
                </h3>
                <ul className="grid gap-2 sm:grid-cols-2">
                  {soon.map((c) => (
                    <li
                      key={c.provider}
                      className="flex items-center gap-3 rounded-lg border p-2.5 opacity-70"
                    >
                      <AppIcon app={c} small />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">{c.label}</p>
                        <p className="truncate text-xs text-muted-foreground">{c.what}</p>
                      </div>
                      <Badge variant="secondary">Soon</Badge>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </CardContent>
      <ConfirmDialog
        open={!!leaving}
        onOpenChange={(open) => !open && setLeaving(null)}
        busy={state.isLoading}
        onConfirm={confirm}
        title={
          leaving && leaving.app.accounts.length > 1
            ? `Disconnect ${leaving.account} from ${leaving.app.label}?`
            : `Disconnect ${leaving?.app.label ?? ""}?`
        }
        description={
          leaving?.app.group === "google"
            ? "Kohda stops using it and forgets the access. Your other Google apps and accounts stay connected. To remove Kohda from your Google account entirely, use your Google account's third-party access page."
            : leaving?.app.kind === "key"
              ? "Kohda stops using it and deletes the API key it kept. You can also delete the key in the app."
              : "Kohda stops reading it and forgets the access. You can connect it again any time."
        }
        confirmLabel="Disconnect"
      />
    </Card>
  );
}

function AppIcon({ app, small }: { app: Connection; small?: boolean }) {
  const Icon = APP_ICONS[app.provider];
  return (
    <span
      className={`grid shrink-0 place-items-center rounded-lg border bg-background ${small ? "size-8" : "size-9"}`}
    >
      <Icon className={small ? "size-4" : "size-4.5"} />
    </span>
  );
}

/** Paste an API key: Kohda checks it with the app before keeping it (encrypted). */
function KeyForm({ app, workspaceId, onDone }: { app: Connection; workspaceId: string; onDone: () => void }) {
  const [key, setKey] = useState("");
  const [error, setError] = useState("");
  const [connect, state] = useConnectKeyMutation();
  const input = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    form.current?.scrollIntoView?.({ behavior: "smooth", block: "center" });
    input.current?.focus({ preventScroll: true });
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!key.trim() || state.isLoading) return;
    setError("");
    try {
      const done = await connect({ id: workspaceId, provider: app.provider, key: key.trim() }).unwrap();
      toast.success(`${app.label} connected${done.account ? ` as ${done.account}` : ""}`);
      onDone();
    } catch (err) {
      setError(errorMessage(err));
      input.current?.focus();
    }
  };

  return (
    <form ref={form} onSubmit={submit} className="mt-3 space-y-2 rounded-lg border bg-muted/40 p-3">
      <label htmlFor={`key-${app.provider}`} className="text-xs text-muted-foreground">
        {app.help}
      </label>
      <div className="flex gap-2">
        <Input
          ref={input}
          id={`key-${app.provider}`}
          type="password"
          autoComplete="off"
          spellCheck={false}
          placeholder={`${app.label} API key`}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          aria-invalid={!!error}
        />
        <Button type="submit" size="sm" className="h-9" disabled={!key.trim() || state.isLoading}>
          {state.isLoading ? "Checking…" : "Connect & verify"}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}
