import { useEffect, useRef, useState } from "react";

import type { VoiceService } from "@/features/voice/voiceApi";
import { VoiceScreen } from "@/features/voice/VoiceScreen";
import { useSpeaker } from "@/hooks/useSpeaker";
import { useVoiceInput } from "@/hooks/useVoiceInput";

type Phase = "listening" | "thinking" | "speaking" | "paused";
const EMPTY_TURNS = 3; // quiet turns before it stops listening by itself

/**
 * Voice chat for a website's visitors: you talk, it sends when you pause, reads its answer aloud, then listens again.
 * The words stay in the chat behind it.
 */
export function VisitorVoice({
  service,
  onAsk,
  onClose,
}: {
  service: VoiceService;
  /** Kohda's answer. `end`: the chat has something to show (a problem, or the message form). */
  onAsk: (text: string) => Promise<{ said: string; end: boolean }>;
  onClose: () => void;
}) {
  const speaker = useSpeaker("", service);
  const [phase, setPhase] = useState<Phase>("paused");
  const now = useRef<Phase>("paused");
  const live = useRef(true);
  const empty = useRef(0);
  const go = (p: Phase) => {
    now.current = p;
    setPhase(p);
  };

  const ear = useVoiceInput({
    service,
    utterance: true,
    onText: (text) => {
      if (!live.current || now.current !== "listening") return;
      if (text) {
        empty.current = 0;
        void send(text);
      } else if (++empty.current >= EMPTY_TURNS) {
        empty.current = 0;
        go("paused");
      } else listen();
    },
  });

  function listen() {
    if (!live.current) return;
    go("listening");
    ear.start();
  }
  async function send(text: string) {
    go("thinking");
    const { said, end } = await onAsk(text);
    if (!live.current) return;
    if (!said) return leave();
    go("speaking");
    speaker.speak(said, () => {
      if (!live.current || now.current !== "speaking") return;
      if (end) leave();
      else listen();
    });
  }
  function leave() {
    live.current = false;
    ear.cancel();
    speaker.cancel();
    onClose();
  }

  const start = useRef(listen);
  const end = useRef(leave);
  useEffect(() => {
    start.current = listen;
    end.current = leave;
  });
  const ready = ear.supported;
  useEffect(() => {
    live.current = true;
    if (ready) start.current();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && end.current();
    window.addEventListener("keydown", onKey);
    return () => {
      live.current = false;
      window.removeEventListener("keydown", onKey);
    };
  }, [ready]);

  const pause = () => {
    go("paused");
    ear.cancel();
    speaker.cancel();
  };
  const hearing = phase === "listening" && ear.state === "transcribing";
  const waiting = phase === "thinking" || hearing || (phase === "speaking" && speaker.loading);
  return (
    <VoiceScreen
      figure={waiting ? "thinking" : phase === "paused" ? "idle" : phase}
      level={ear.level}
      caption={
        !ready
          ? "This browser can't use the microphone here."
          : (ear.error ??
            {
              listening: hearing ? "Got it…" : "Listening… pause when you're done",
              thinking: "Thinking…",
              speaking: speaker.loading ? "Getting the voice ready…" : "Tap Kohda to interrupt",
              paused: "Paused. Tap Kohda to talk.",
            }[phase])
      }
      label={
        {
          listening: "Send what I said",
          thinking: "Kohda",
          speaking: "Stop speaking",
          paused: "Start listening",
        }[phase]
      }
      muted={phase === "paused"}
      busy={phase === "thinking" || hearing}
      supported={ready}
      onFigure={() => {
        if (phase === "listening") ear.stop();
        else {
          speaker.cancel();
          listen();
        }
      }}
      onMute={() => (phase === "paused" ? listen() : pause())}
      onChat={leave}
      onEnd={leave}
      onLanguage={() => {
        if (phase !== "listening") return;
        ear.cancel();
        listen();
      }}
    />
  );
}
