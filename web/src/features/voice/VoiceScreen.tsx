import { MessageSquare, Mic, MicOff, X } from "lucide-react";
import type { CSSProperties, ReactNode } from "react";

import { KohdaAvatar, type KohdaAvatarState } from "@/components/kohda/KohdaAvatar";
import { LanguagePicker } from "@/features/voice/LanguagePicker";
import { cn } from "@/lib/utils";

type Props = {
  figure: KohdaAvatarState;
  /** How loud the person speaks, 0 to 1. */
  level: number;
  caption: string;
  /** What a tap on Kohda does now. */
  label: string;
  muted: boolean;
  busy: boolean;
  supported: boolean;
  onFigure: () => void;
  onMute: () => void;
  onChat: () => void;
  onEnd: () => void;
  onLanguage: () => void;
  children?: ReactNode;
};

/** What voice mode looks like: only Kohda's figure, what it's doing, and call controls. */
export function VoiceScreen(p: Props) {
  return (
    <div
      role="dialog"
      aria-label="Voice mode"
      data-state={p.muted ? "paused" : p.figure}
      className="absolute inset-0 z-30 flex animate-in flex-col items-center gap-4 overflow-y-auto bg-background px-4 pt-4 pb-[max(1.25rem,env(safe-area-inset-bottom))] fade-in-0"
      style={{
        backgroundImage:
          "radial-gradient(ellipse 80% 45% at 50% 22%, color-mix(in oklab, var(--primary) 9%, transparent), transparent 75%)",
      }}
    >
      <div className="flex w-full max-w-xl items-center justify-between">
        <span className="text-sm font-medium text-muted-foreground">Voice mode</span>
        <LanguagePicker look="chip" onChange={p.onLanguage} />
      </div>

      <div className="my-auto flex w-full max-w-xl flex-col items-center gap-4">
        <div className="w-[min(16rem,70%,38dvh)]" style={{ "--kohda-voice-level": p.level } as CSSProperties}>
          <button
            type="button"
            onClick={p.onFigure}
            disabled={p.busy || !p.supported}
            aria-label={p.label}
            className={cn(
              "grid aspect-[200/220] w-full place-items-center rounded-3xl outline-none focus-visible:ring-4 focus-visible:ring-ring/50",
              p.muted && "[&_svg]:brightness-[.97] [&_svg]:grayscale-[.75]",
            )}
          >
            <KohdaAvatar state={p.figure} />
          </button>
        </div>
        <p
          className="min-h-12 max-w-md text-center text-base [overflow-wrap:anywhere]"
          role="status"
          aria-live="polite"
        >
          {p.caption}
        </p>
        {p.children}
      </div>

      <div className="flex items-center justify-center gap-3">
        <button
          type="button"
          onClick={p.onMute}
          disabled={!p.supported}
          aria-pressed={p.muted}
          aria-label={p.muted ? "Unmute the microphone" : "Mute the microphone"}
          title={p.muted ? "Unmute" : "Mute"}
          className={cn(
            "grid size-12 place-items-center rounded-full border bg-card transition-colors focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none",
            p.muted && "border-foreground bg-foreground text-background",
          )}
        >
          {p.muted ? <MicOff className="size-5" /> : <Mic className="size-5" />}
        </button>
        <button
          type="button"
          onClick={p.onChat}
          className="inline-flex h-12 items-center gap-2 rounded-full border bg-card px-5 text-sm font-semibold focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          <MessageSquare className="size-4" aria-hidden />
          Go to chat
        </button>
        <button
          type="button"
          onClick={p.onEnd}
          aria-label="End voice"
          title="End voice"
          className="grid size-12 place-items-center rounded-full bg-red-700 text-white focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          <X className="size-5" />
        </button>
      </div>
    </div>
  );
}
