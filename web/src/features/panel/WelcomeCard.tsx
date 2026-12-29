import { Check, Compass, Loader2, Volume2, VolumeX } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { Connection } from "@/api/types";
import { KohdaFace } from "@/components/kohda/KohdaFace";
import { Button } from "@/components/ui/button";
import { openInApp } from "@/features/chat/links";
import { APP_ICONS } from "@/features/connections/AppIcons";
import { useConnectionsQuery, useConnectLinkMutation } from "@/features/connections/connectionsApi";
import { useReader } from "@/features/voice/reader";
import { useVoiceStatusQuery } from "@/features/voice/voiceApi";
import { type PanelWelcome, tellPage, welcomeSeen } from "@/lib/panel";

const VOICE = "welcome";
let greeted = false; // said by itself once, however often the card comes and goes

/**
 * What someone new sees when the app opens the chat for them: Kohda says hello (out loud where the browser allows it),
 * offers to connect their everyday apps, and explains any part of the app they tap, by voice. The app writes it all
 * (AGENT.md 'welcome:').
 */
export function WelcomeCard({
  welcome,
  workspaceId,
  disabled,
  onTopic,
  onClose,
}: {
  welcome: PanelWelcome;
  workspaceId: string;
  disabled?: boolean;
  onTopic: (question: string) => void;
  onClose: () => void;
}) {
  const reader = useReader();
  const { read, stop, available } = reader;
  const speaking = reader.speakingKey === VOICE;
  const voice = useVoiceStatusQuery({ workspaceId });
  const settled = !voice.isLoading; // which voice it has: before that, it would be the browser's
  // The app opened the chat for them: say hello once. (A browser that blocks sound just stays quiet.)
  useEffect(() => {
    if (!welcomeSeen() || greeted || !available || !settled) return;
    const soon = window.setTimeout(() => {
      greeted = true;
      read(VOICE, welcome.text);
    }, 300);
    return () => window.clearTimeout(soon);
  }, [available, settled, read, welcome.text]);
  // Gone: stop the greeting, but never an answer that is being read by then.
  const greeting = useRef(false);
  useEffect(() => {
    greeting.current = speaking;
  }, [speaking]);
  useEffect(() => () => void (greeting.current && stop()), [stop]);

  return (
    <div className="space-y-6">
      <header className="flex flex-col items-center text-center">
        <span
          className="kohda-alive grid size-16 place-items-center rounded-2xl bg-primary/10 text-[1.6rem]"
          aria-hidden
        >
          <KohdaFace expression={speaking ? "speaking" : "idle"} />
        </span>
        <h1 className="mt-4 text-2xl font-semibold tracking-tight">{welcome.title}</h1>
        {/* Said, not shown. Screen readers still get it, and so does someone without any voice. */}
        <p className={available ? "sr-only" : "mt-2 text-left text-sm leading-relaxed text-muted-foreground"}>
          {welcome.text}
        </p>
        {available && (
          <Button
            variant="ghost"
            size="sm"
            className="mt-2"
            onClick={() => (speaking ? stop() : read(VOICE, welcome.text))}
          >
            {speaking && reader.loading ? (
              <Loader2 className="size-4 animate-spin" aria-hidden />
            ) : speaking ? (
              <VolumeX className="size-4" aria-hidden />
            ) : (
              <Volume2 className="size-4" aria-hidden />
            )}
            {speaking ? "Stop" : "Hear it"}
          </Button>
        )}
      </header>

      <ConnectApps apps={welcome.connect} workspaceId={workspaceId} />

      {!!welcome.topics.length && (
        <section aria-labelledby="welcome-topics">
          <h2 id="welcome-topics" className="text-sm font-medium">
            What should I explain?
          </h2>
          <p className="text-xs text-muted-foreground">Tap one and I'll tell you about it out loud.</p>
          <ul className="mt-2.5 grid grid-cols-2 gap-2">
            {welcome.topics.map((t) => (
              <li key={t.label}>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onTopic(t.ask)}
                  className="flex h-full w-full items-center gap-2 rounded-xl border bg-card px-3 py-2.5 text-left text-sm font-medium transition-colors outline-none hover:border-primary/40 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                >
                  <Volume2 className="size-4 shrink-0 text-primary" aria-hidden />
                  {t.label}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        {welcome.tour && (
          <Button asChild variant="outline" size="sm">
            <a
              href={welcome.tour}
              onClick={(e) => {
                openInApp(e, welcome.tour);
                tellPage({ type: "kohda:minimize" }); // the tour is on the page behind the chat
              }}
            >
              <Compass className="size-4" aria-hidden /> Show me around
            </a>
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={onClose}>
          Skip for now
        </Button>
      </div>
    </div>
  );
}

function ConnectApps({ apps, workspaceId }: { apps: string[]; workspaceId: string }) {
  const list = useConnectionsQuery(workspaceId, { skip: !apps.length });
  const [link] = useConnectLinkMutation();
  const [busy, setBusy] = useState<string | null>(null);
  const { refetch, isUninitialized } = list;
  // Back from the sign-in window (its own message can be lost when Google closes it off).
  const again = useCallback(() => {
    if (!isUninitialized) void refetch();
  }, [refetch, isUninitialized]);
  useEffect(() => {
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [again]);

  const shown = apps
    .map((a) => list.data?.find((c) => c.provider === a))
    .filter((c): c is Connection => !!c && c.available && c.kind === "oauth");
  if (!shown.length) return null;

  const connect = async (app: Connection) => {
    // Opened by the tap itself: a window opened after waiting for the address is blocked as a pop-up.
    const popup = window.open("", "kohda-connect", "popup,width=520,height=700");
    if (!popup)
      return void toast.error("Your browser blocked the sign-in window. Allow pop-ups, then try again.");
    setBusy(app.provider);
    try {
      const { url } = await link({ id: workspaceId, provider: app.provider }).unwrap();
      popup.location.href = new URL(url, window.location.href).href;
    } catch (e) {
      popup.close();
      toast.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section aria-labelledby="welcome-apps">
      <h2 id="welcome-apps" className="text-sm font-medium">
        Connect your apps
      </h2>
      <p className="text-xs text-muted-foreground">
        Only you can use them here. I ask before I change anything.
      </p>
      <ul className="mt-2 divide-y rounded-xl border bg-card px-3">
        {shown.map((c) => {
          const Icon = APP_ICONS[c.provider];
          const done = !!c.account && !c.reconnect;
          return (
            <li key={c.provider} className="flex items-center gap-3 py-2.5">
              <Icon className="size-5 shrink-0" />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{c.label}</p>
                <p className="truncate text-xs text-muted-foreground">{done ? c.account : c.what}</p>
              </div>
              {done ? (
                <span className="flex items-center gap-1 text-xs font-medium text-primary">
                  <Check className="size-4" aria-hidden /> Connected
                </span>
              ) : (
                <Button
                  size="sm"
                  disabled={busy === c.provider}
                  aria-label={`Connect ${c.label}`}
                  onClick={() => void connect(c)}
                >
                  {busy === c.provider && <Loader2 className="size-4 animate-spin" aria-hidden />}
                  {c.reconnect ? "Reconnect" : "Connect"}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
