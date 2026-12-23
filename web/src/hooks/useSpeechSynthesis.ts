import { useCallback, useEffect, useState } from "react";

export const speechSynthesisSupported = typeof window !== "undefined" && "speechSynthesis" in window;

/** Plain words for reading aloud: no Markdown marks, links read as their text, code blocks skipped. */
export function speakable(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " (code shown on screen) ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/[*_~>|]/g, "")
    .replace(/^\s*[-+]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** Reads answers aloud with the browser's own voices. */
export function useSpeechSynthesis() {
  const [speaking, setSpeaking] = useState(false);

  const cancel = useCallback(() => {
    if (!speechSynthesisSupported) return;
    window.speechSynthesis.cancel();
    setSpeaking(false);
  }, []);

  const speak = useCallback((text: string, onDone?: () => void) => {
    const words = speakable(text);
    if (!speechSynthesisSupported || !words) {
      onDone?.();
      return;
    }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(words);
    u.lang = navigator.language || "en-US";
    const voice = window.speechSynthesis.getVoices().find((v) => v.lang === u.lang && v.localService);
    if (voice) u.voice = voice;
    u.onend = () => {
      setSpeaking(false);
      onDone?.();
    };
    u.onerror = () => {
      setSpeaking(false);
      onDone?.();
    };
    setSpeaking(true);
    window.speechSynthesis.speak(u);
  }, []);

  useEffect(() => cancel, [cancel]);

  return { supported: speechSynthesisSupported, speaking, speak, cancel };
}
