import { useCallback, useEffect, useRef, useState } from "react";

import { speakAudio, useVoiceStatusQuery, type VoiceService } from "@/features/voice/voiceApi";
import { panelState, speakInApp } from "@/lib/panel";
import { speakable, useSpeechSynthesis } from "@/hooks/useSpeechSynthesis";

/**
 * Reads answers aloud. In an app's chat panel: in the app's own voice, when it has one. Else, or if that fails:
 * ElevenLabs through Kohda, then the browser's voice.
 */
export function useSpeaker(workspaceId: string, service?: VoiceService) {
  const asked = useVoiceStatusQuery({ workspaceId }, { skip: !!service });
  const status = service ? { data: service.status } : asked;
  const browser = useSpeechSynthesis();
  const { speak: say, cancel: hush } = browser;
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false); // fetching the voice from ElevenLabs
  const own = !!panelState()?.speak && !status.data?.off;
  const audio = useRef<HTMLAudioElement | null>(null);
  const abort = useRef<AbortController | null>(null);

  const stopAudio = useCallback(() => {
    abort.current?.abort();
    abort.current = null;
    const a = audio.current;
    audio.current = null;
    if (a) {
      a.pause();
      URL.revokeObjectURL(a.src);
    }
    setPlaying(false);
    setLoading(false);
  }, []);

  const speak = useCallback(
    (text: string, onDone: () => void, onBlocked = onDone) => {
      stopAudio();
      hush();
      const words = speakable(text);
      if (!words) return onDone();
      const kohdas = !!status.data?.speak;
      if (!own && !kohdas) return say(words, onDone);
      const a = new AbortController();
      abort.current = a;
      setPlaying(true);
      setLoading(true);
      const fetched = own ? speakInApp(words, a.signal) : null;
      (fetched
        ? fetched.catch((e: unknown) => {
            if (a.signal.aborted || !kohdas) throw e;
            console.warn("Kohda: the app's voice failed, using Kohda's.", e);
            return speakAudio(workspaceId, words, a.signal);
          })
        : service
          ? service.speak(a.signal)
          : speakAudio(workspaceId, words, a.signal)
      )
        .then((mp3) => {
          if (a.signal.aborted) return;
          setLoading(false);
          const el = new Audio(URL.createObjectURL(mp3));
          audio.current = el;
          const end = () => {
            if (audio.current !== el) return;
            stopAudio();
            onDone();
          };
          el.onended = end;
          el.onerror = end;
          return el.play();
        })
        .catch((e: unknown) => {
          if (a.signal.aborted) return;
          stopAudio();
          // The browser wants a tap before any sound: its own voice wouldn't be heard either.
          if (e instanceof DOMException && e.name === "NotAllowedError") return onBlocked();
          console.warn("Kohda: reading aloud failed, using the browser's voice.", e);
          say(words, onDone); // the voice service failed: still say it
        });
    },
    [workspaceId, service, own, status.data?.speak, say, hush, stopAudio],
  );

  const cancel = useCallback(() => {
    stopAudio();
    hush();
  }, [stopAudio, hush]);

  useEffect(() => stopAudio, [stopAudio]);

  return {
    speaking: playing || browser.speaking,
    /** Waiting for ElevenLabs' audio. */
    loading,
    speak,
    cancel,
    /** ElevenLabs through Kohda, or at least the browser's voice. */
    supported: own || !!status.data?.speak || browser.supported,
  };
}
