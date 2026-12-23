import { useCallback, useEffect, useRef, useState } from "react";

/** The browser's speech recognition (Chrome, Edge, Safari). Firefox has none: `supported` is false there. */
const Recognition =
  typeof window === "undefined" ? undefined : (window.SpeechRecognition ?? window.webkitSpeechRecognition);

export const speechRecognitionSupported = !!Recognition;

const MESSAGES: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings.",
  "service-not-allowed": "Microphone access is blocked. Allow it in your browser's site settings.",
  "audio-capture": "No microphone was found.",
  network: "Speech recognition needs an internet connection.",
};

type Options = {
  /** Keep listening across pauses (dictation) or stop after one phrase (voice chat). */
  continuous?: boolean;
  lang?: string;
  /** Each finished phrase. */
  onFinal?: (text: string) => void;
  /** Recognition stopped by itself (silence) or by stop(). */
  onEnd?: () => void;
};

export function useSpeechRecognition({ continuous = true, lang, onFinal, onEnd }: Options = {}) {
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const engine = useRef<SpeechRecognition | null>(null);
  const handlers = useRef({ onFinal, onEnd });
  useEffect(() => {
    handlers.current = { onFinal, onEnd };
  });

  const stop = useCallback(() => engine.current?.stop(), []);

  const start = useCallback(() => {
    if (!Recognition) return;
    const old = engine.current;
    engine.current = null;
    old?.abort();
    const r = new Recognition();
    r.lang = lang ?? navigator.language ?? "en-US";
    r.continuous = continuous;
    r.interimResults = true;
    r.onresult = (e) => {
      if (engine.current !== r) return; // a stopped engine's late event
      let partial = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const result = e.results[i]!;
        const text = result[0]?.transcript ?? "";
        if (result.isFinal) handlers.current.onFinal?.(text.trim());
        else partial += text;
      }
      setInterim(partial);
    };
    r.onerror = (e) => {
      if (engine.current !== r) return;
      if (e.error !== "no-speech" && e.error !== "aborted")
        setError(MESSAGES[e.error] ?? "Couldn't hear that. Try again.");
    };
    r.onend = () => {
      if (engine.current !== r) return;
      engine.current = null;
      setListening(false);
      setInterim("");
      handlers.current.onEnd?.();
    };
    setError(null);
    engine.current = r;
    try {
      r.start();
      setListening(true);
    } catch {
      engine.current = null;
      setError("Couldn't start the microphone. Try again.");
    }
  }, [continuous, lang]);

  useEffect(
    () => () => {
      const r = engine.current;
      engine.current = null;
      r?.abort();
    },
    [],
  );

  return { supported: speechRecognitionSupported, listening, interim, error, start, stop };
}
