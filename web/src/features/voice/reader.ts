import { createContext, useContext } from "react";

/**
 * One voice for the whole app (ReadAloudProvider in the app shell): a chat answer's Read aloud button, "read every
 * answer aloud", and voice mode all go through it, so two things are never read at once.
 */
export type Reader = {
  available: boolean;
  /** What's being read (a message's key), or null. */
  speakingKey: string | null;
  /** The voice is still on its way from ElevenLabs. */
  loading: boolean;
  read: (key: string, text: string, onDone?: () => void) => void;
  stop: () => void;
};

export const ReaderContext = createContext<Reader | null>(null);

export function useReader(): Reader {
  const reader = useContext(ReaderContext);
  if (!reader) throw new Error("useReader needs ReadAloudProvider (the app shell has it).");
  return reader;
}

/** A message's key for the reader: its chat and its place in it. */
export const messageKey = (threadId: string, index: number) => `${threadId}:${index}`;
