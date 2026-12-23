import { type ReactNode, useCallback, useMemo, useRef, useState } from "react";

import { type Reader, ReaderContext } from "@/features/voice/reader";
import { useSpeaker } from "@/hooks/useSpeaker";

export function ReadAloudProvider({ workspaceId, children }: { workspaceId: string; children: ReactNode }) {
  const speaker = useSpeaker(workspaceId);
  const [speakingKey, setSpeakingKey] = useState<string | null>(null);
  const turn = useRef(0); // a newer read (or a stop) wins over one still finishing
  const { speak, cancel } = speaker;

  const read = useCallback(
    (key: string, text: string, onDone?: () => void) => {
      const mine = ++turn.current;
      setSpeakingKey(key);
      speak(text, () => {
        if (mine !== turn.current) return;
        setSpeakingKey(null);
        onDone?.();
      });
    },
    [speak],
  );
  const stop = useCallback(() => {
    turn.current++;
    cancel();
    setSpeakingKey(null);
  }, [cancel]);

  const value = useMemo<Reader>(
    () => ({ available: speaker.supported, speakingKey, loading: speaker.loading, read, stop }),
    [speaker.supported, speaker.loading, speakingKey, read, stop],
  );
  return <ReaderContext.Provider value={value}>{children}</ReaderContext.Provider>;
}
