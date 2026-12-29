import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { Connection } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useConnectionsQuery, useConnectKeyMutation } from "@/features/connections/connectionsApi";

/** Paste an API key: Kohda checks it with the app before keeping it (encrypted). */
export function KeyForm({
  app,
  workspaceId,
  onDone,
}: {
  app: Connection;
  workspaceId: string;
  onDone: () => void;
}) {
  const [key, setKey] = useState("");
  const [second, setSecond] = useState("");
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
      const done = await connect({
        id: workspaceId,
        provider: app.provider,
        key: key.trim(),
        second: second.trim() || undefined,
      }).unwrap();
      toast.success(`${app.label} connected${done.account ? ` as ${done.account}` : ""}`);
      onDone();
    } catch (err) {
      setError(errorMessage(err));
      input.current?.focus();
    }
  };

  const submitButton = (
    <Button type="submit" size="sm" className="h-9" disabled={!key.trim() || state.isLoading}>
      {state.isLoading ? "Checking…" : "Connect & verify"}
    </Button>
  );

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
        {!app.second && submitButton}
      </div>
      {app.second && (
        <>
          <label htmlFor={`second-${app.provider}`} className="block text-xs text-muted-foreground">
            {app.second}
          </label>
          <div className="flex gap-2">
            <Input
              id={`second-${app.provider}`}
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="Optional"
              value={second}
              onChange={(e) => setSecond(e.target.value)}
              aria-invalid={!!error}
            />
            {submitButton}
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}

/** The same form inside an app's chat panel, under the answer that asked for it: nobody leaves the app for a key. */
export function ChatKeyForm({
  workspaceId,
  provider,
  onDone,
}: {
  workspaceId: string;
  provider: string;
  onDone: () => void;
}) {
  const list = useConnectionsQuery(workspaceId);
  const app = list.data?.find((c) => c.provider === provider);
  if (app)
    return (
      <div className="basis-full">
        <KeyForm app={app} workspaceId={workspaceId} onDone={onDone} />
      </div>
    );
  return (
    <p className="basis-full text-xs text-muted-foreground" role={list.isError ? "alert" : "status"}>
      {list.isError ? errorMessage(list.error) : "Opening…"}
    </p>
  );
}
