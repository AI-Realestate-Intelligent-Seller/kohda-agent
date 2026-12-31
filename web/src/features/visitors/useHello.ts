import { useCallback, useEffect, useRef, useState } from "react";

import type { VoiceService } from "@/features/voice/voiceApi";
import { useSpeaker } from "@/hooks/useSpeaker";

/**
 * The greeting said aloud, once, when the chat opened for someone new. A browser that wants a click before any sound
 * gets it at their first click in the chat, unless they are asking something by then.
 */
export function useHello(service: VoiceService, text: string) {
  const { speak, cancel, supported, loading } = useSpeaker("", service);
  const [saying, setSaying] = useState(false);
  const [waiting, setWaiting] = useState(false); // for that click
  const over = useRef(false);
  const kohdas = service.status.speak;

  const say = useCallback(() => {
    setWaiting(false);
    setSaying(true);
    speak(
      text,
      () => setSaying(false),
      () => {
        setSaying(false);
        setWaiting(!over.current);
      },
    );
  }, [speak, text]);

  const stop = useCallback(() => {
    over.current = true;
    setWaiting(false);
    setSaying(false);
    cancel();
  }, [cancel]);

  const start = useCallback(() => {
    if (over.current || service.status.off || !supported) return;
    // the browser's own voice says nothing, and doesn't tell, before a click
    if (!kohdas && navigator.userActivation?.hasBeenActive === false) setWaiting(true);
    else say();
  }, [service, supported, kohdas, say]);

  useEffect(() => {
    if (!waiting) return;
    const onClick = () => !over.current && say();
    window.addEventListener("click", onClick, { once: true });
    return () => window.removeEventListener("click", onClick);
  }, [waiting, say]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source === window.parent && (event.data as { type?: string })?.type === "kohda:closed")
        stop();
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [stop]);

  return { available: supported && !service.status.off, saying, loading, start, say, stop };
}
