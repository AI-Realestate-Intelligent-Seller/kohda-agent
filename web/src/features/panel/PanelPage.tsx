import { AlertCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { apiErrorFrom } from "@/api/errors";
import { baseApi } from "@/api/baseApi";
import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { config } from "@/lib/config";
import { PanelBar } from "@/features/panel/PanelBar";
import { type PanelWelcome, panelView, setPanel, tellApp } from "@/lib/panel";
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

  useEffect(() => {
    if (topLevel) return;
    let done = false;
    const onMessage = async (event: MessageEvent) => {
      const data = event.data as { type?: string; token?: string; name?: unknown; email?: unknown };
      if (done || event.source !== window.parent || data?.type !== "kohda:token" || !data.token) return;
      done = true;
      try {
        const res = await fetch(`${config.apiUrl}/panel/${encodeURIComponent(publicId)}/session`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            token: data.token,
            origin: event.origin,
            name: typeof data.name === "string" ? data.name : undefined,
            email: typeof data.email === "string" ? data.email : undefined,
          }),
        });
        const body = (await res.json().catch(() => null)) as Session | null;
        if (!res.ok || !body) throw apiErrorFrom(res.status, body);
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
        navigate(`/w/${body.workspace.id}/chat`, { replace: true });
      } catch (e) {
        setProblem(e instanceof Error ? e.message : "The panel couldn't open.");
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
        ) : (
          <FullPageSpinner label="Opening" />
        )}
      </div>
    </div>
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
