import { AlertCircle } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { ApiError, apiErrorFrom } from "@/api/errors";
import { baseApi } from "@/api/baseApi";
import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { config } from "@/lib/config";
import { PanelBar } from "@/features/panel/PanelBar";
import { keptChat, type PanelWelcome, panelView, setPanel, tellApp } from "@/lib/panel";
import type { AppColours } from "@/lib/panelColours";

type Session = {
  session: string;
  origin: string;
  apiBase: string;
  workspace: { id: string };
  colours: AppColours | null;
  promptIdeas: string[];
  uploads?: string;
  speak?: string;
  welcome?: PanelWelcome | null;
};

/**
 * /panel/:publicId — the start of the chat panel inside an app. The app's script (kohda-panel.js) opens this page in
 * an iframe, then sends the app's signed token for who is signed in. Kohda checks it and the page's address, and
 * the panel opens on the normal chat, with a bearer session instead of a cookie.
 */
export function PanelPage() {
  const { publicId = "" } = useParams();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const topLevel = window.self === window.top;
  const [problem, setProblem] = useState<string | null>(
    topLevel ? "This page opens inside an app, from its Kohda script tag." : null,
  );

  const [confirm, setConfirm] = useState<string | null>(null); // why Kohda wants to check their email first
  const asked = useRef<{ path: "session" | "code"; code?: string; done?: (problem?: string) => void } | null>(
    {
      path: "session",
    },
  );

  /** Asks the app for a fresh token (they last a minute in some apps); the answer goes on in onMessage. */
  const ask = (path: "session" | "code", code?: string) =>
    new Promise<string | undefined>((resolve) => {
      const timer = window.setTimeout(() => {
        asked.current = null;
        resolve("The app didn't answer. Check that you're signed in, then try again.");
      }, 20000);
      asked.current = {
        path,
        code,
        done: (problem) => {
          window.clearTimeout(timer);
          resolve(problem);
        },
      };
      window.parent.postMessage({ type: "kohda:ready" }, "*");
    });

  useEffect(() => {
    if (topLevel) return;
    const onMessage = async (event: MessageEvent) => {
      const data = event.data as { type?: string; token?: string; name?: unknown; email?: unknown };
      const now = asked.current;
      if (!now || event.source !== window.parent || data?.type !== "kohda:token" || !data.token) return;
      asked.current = null;
      try {
        const res = await fetch(`${config.apiUrl}/panel/${encodeURIComponent(publicId)}/${now.path}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            token: data.token,
            origin: event.origin,
            name: typeof data.name === "string" ? data.name : undefined,
            email: typeof data.email === "string" ? data.email : undefined,
            code: now.code,
          }),
        });
        const body = (await res.json().catch(() => null)) as Session | null;
        if (!res.ok || !body) throw apiErrorFrom(res.status, body);
        if (now.path === "code") return now.done?.();
        setPanel({
          publicId,
          session: body.session,
          origin: body.origin,
          apiBase: body.apiBase,
          workspaceId: body.workspace.id,
          colours: body.colours,
          promptIdeas: body.promptIdeas,
          uploads: body.uploads,
          speak: body.speak,
          welcome: body.welcome,
        });
        dispatch(baseApi.util.resetApiState()); // everything again, as the panel's person
        tellApp({ type: "kohda:opened" });
        if (panelView()?.welcome && !body.welcome) tellApp({ type: "kohda:nowelcome" }); // the app shows its own instead
        navigate(keptChat(body.workspace.id) ?? `/w/${body.workspace.id}/chat`, { replace: true });
      } catch (e) {
        const why = e instanceof Error ? e.message : "The panel couldn't open.";
        if (now.done) return now.done(why);
        if (e instanceof ApiError && e.code === "confirm_email") setConfirm(why);
        else setProblem(why);
        window.parent.postMessage({ type: "kohda:failed" }, event.origin);
      }
    };
    window.addEventListener("message", onMessage);
    window.parent.postMessage({ type: "kohda:ready" }, "*"); // carries nothing: the token comes back to us
    return () => window.removeEventListener("message", onMessage);
  }, [publicId, navigate, dispatch, topLevel]);

  return (
    <div className="flex h-full flex-col">
      {!topLevel && <PanelBar title="Assistant" />}
      <div className="min-h-0 flex-1">
        {problem ? (
          <div className="p-6">
            <Alert variant="destructive">
              <AlertCircle className="size-4" />
              <AlertDescription>{problem}</AlertDescription>
            </Alert>
          </div>
        ) : confirm ? (
          <ConfirmEmail why={confirm} ask={ask} />
        ) : (
          <FullPageSpinner label="Opening" />
        )}
      </div>
    </div>
  );
}

/** A team member whose email the app's sign-in doesn't vouch for: a code from their inbox, once. */
function ConfirmEmail({
  why,
  ask,
}: {
  why: string;
  ask: (path: "session" | "code", code?: string) => Promise<string | undefined>;
}) {
  const [sent, setSent] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | undefined>();
  const run = async (path: "session" | "code", typed?: string) => {
    setBusy(true);
    const said = await ask(path, typed);
    setBusy(false);
    setProblem(said);
    if (path === "code" && !said) setSent(true);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run("session", code);
  };
  return (
    <form onSubmit={submit} className="space-y-4 p-6 text-sm">
      <p>{why}</p>
      {sent && (
        <div className="space-y-1.5">
          <Label htmlFor="panel-code">The 6-digit code from the email</Label>
          <Input
            id="panel-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={10}
            required
            autoFocus
          />
        </div>
      )}
      {problem && (
        <p role="alert" className="text-destructive">
          {problem}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {sent && (
          <Button type="submit" size="sm" disabled={busy || !code.trim()}>
            Open the chat
          </Button>
        )}
        <Button
          type="button"
          size="sm"
          variant={sent ? "ghost" : "default"}
          disabled={busy}
          onClick={() => void run("code")}
        >
          {sent ? "Send a new code" : "Email me a code"}
        </Button>
      </div>
    </form>
  );
}

/** /panel/connected — where a panel's Connect popup lands: tell the panel, then close. */
export function PanelConnectedPage() {
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    window.opener?.postMessage(
      { type: "kohda:connected", app: params.get("connected"), error: params.get("connect_error") },
      window.location.origin,
    );
    window.setTimeout(() => window.close(), 300);
  }, []);
  const error = new URLSearchParams(window.location.search).get("connect_error");
  return <p className="p-6 text-sm">{error ?? "Connected. You can close this window."}</p>;
}
