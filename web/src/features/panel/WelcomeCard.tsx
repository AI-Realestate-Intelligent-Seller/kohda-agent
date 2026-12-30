import { ChevronRight, Compass, Loader2, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef } from "react";

import { KohdaFace } from "@/components/kohda/KohdaFace";
import { Button } from "@/components/ui/button";
import { openInApp } from "@/features/chat/links";
import { ConnectApps } from "@/features/connections/ConnectApps";
import { useReader } from "@/features/voice/reader";
import { useVoiceStatusQuery } from "@/features/voice/voiceApi";
import { type PanelWelcome, tellPage, welcomeSeen } from "@/lib/panel";

const VOICE = "welcome";
let greeted = false; // said by itself once, however often the card comes and goes

/**
 * What someone new sees when the app opens the chat for them: Kohda says hello (out loud where the browser allows it),
 * explains any part of the app they tap, by voice, and has one button for connecting their apps. The app writes it all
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
    <div className="-mt-4 space-y-4 sm:mt-0 sm:space-y-6">
      <header className="flex items-center gap-3">
        <span
          className="kohda-alive grid size-12 shrink-0 place-items-center rounded-xl bg-primary/10 text-[1.25rem]"
          aria-hidden
        >
          <KohdaFace expression={speaking ? "speaking" : "idle"} />
        </span>
        <div className="min-w-0 flex-1">
          <h1 className="text-lg leading-tight font-semibold tracking-tight text-balance">{welcome.title}</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">I'm Kohda, your assistant.</p>
        </div>
        {available && (
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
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
      {/* Said, not shown. Screen readers still get it, and so does someone without any voice. */}
      <p className={available ? "sr-only" : "text-sm leading-relaxed text-muted-foreground"}>
        {welcome.text}
      </p>

      {!!welcome.topics.length && (
        <section aria-labelledby="welcome-topics">
          <h2 id="welcome-topics" className="text-sm font-medium">
            Where would you like to start?
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {available ? "Pick one and I'll explain it out loud." : "Pick one and I'll explain it."}
          </p>
          <ul className="mt-3 grid grid-cols-2 gap-2">
            {welcome.topics.map((t) => (
              <li key={t.label} className="last:odd:col-span-2">
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onTopic(t.ask)}
                  className="flex h-full min-h-10 w-full items-center justify-between gap-2 rounded-lg border bg-card px-3 py-2 text-left text-sm font-medium transition-colors outline-none hover:border-primary/40 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                >
                  {t.label}
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {!!welcome.connect.length && <ConnectApps workspaceId={workspaceId} />}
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
        <Button variant="ghost" size="sm" className="ml-auto" onClick={onClose}>
          Skip for now
        </Button>
      </div>
    </div>
  );
}
