import { useCallback, useEffect, useRef, useState } from "react";

import { speakAudio, useVoiceStatusQuery } from "@/features/voice/voiceApi";
import { speakable, useSpeechSynthesis } from "@/hooks/useSpeechSynthesis";

/** Reads answers aloud: ElevenLabs (through Kohda) when it's set up, otherwise, or if it fails, the browser's voice. */
export function useSpeaker(workspaceId: string) {
  const status = useVoiceStatusQuery({ workspaceId });
  const browser = useSpeechSynthesis();
  const { speak: say, cancel: hush } = browser;
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false); // fetching the voice from ElevenLabs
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
    (text: string, onDone: () => void) => {
      stopAudio();
      hush();
      const words = speakable(text);
      if (!words) return onDone();
      if (!status.data?.speak) return say(words, onDone);
      const a = new AbortController();
      abort.current = a;
      setPlaying(true);
      setLoading(true);
      speakAudio(workspaceId, words, a.signal)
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
        .catch(() => {
          if (a.signal.aborted) return;
          stopAudio();
          say(words, onDone); // the voice service failed: still say it
        });
    },
    [workspaceId, status.data?.speak, say, hush, stopAudio],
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
    supported: !!status.data?.speak || browser.supported,
  };
}
