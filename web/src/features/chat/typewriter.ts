import { useEffect, useState } from "react";

/**
 * Kohda's answer appears word by word, like ChatGPT. Claude sends text in uneven bursts; this reveals what has
 * arrived at a steady pace (faster the further behind it is), always ending on a whole word.
 *
 * The hand-over: while an answer streams, the live block reports how much it has shown (noteLive). When the finished
 * chat arrives, the saved message carries on typing from there (handOff / takeHandOff), so nothing jumps.
 */

const reduced = () =>
  typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** How far to reveal next: a share of what's waiting (at least a few letters), then on to the end of that word. */
export function nextStop(text: string, shown: number): number {
  const backlog = text.length - shown;
  if (backlog <= 0) return text.length;
  let to = shown + Math.max(3, Math.ceil(backlog * 0.08));
  if (to >= text.length) return text.length;
  while (to < text.length && !/\s/.test(text[to]!)) to++;
  return to;
}

/** `text` as revealed so far. `from` = how much shows at once (undefined: all of it, for messages from before). */
export function useTypewriter(text: string, from?: number): string {
  const [shown, setShown] = useState(() =>
    from === undefined || reduced() ? text.length : Math.min(from, text.length),
  );
  const current = Math.min(shown, text.length);

  // One step a frame; each step shows more, which runs this again until everything that arrived is shown.
  useEffect(() => {
    if (current >= text.length) return;
    const frame = requestAnimationFrame(() => setShown(nextStop(text, current)));
    return () => cancelAnimationFrame(frame);
  }, [current, text]);

  return text.slice(0, current);
}

let liveShown = 0;
let pending: { threadId: string; from: number } | null = null;

/** The live answer reports how much of it is on screen. */
export function noteLive(shown: number) {
  liveShown = shown;
}

/** The answer finished: its saved message in this chat continues from where the live one was. */
export function handOff(threadId: string) {
  pending = { threadId, from: liveShown };
  liveShown = 0;
}

/** Where the newest saved answer of this chat starts typing from, if it was just streamed (read, not cleared). */
export function peekHandOff(threadId: string | null): number | undefined {
  return pending && pending.threadId === threadId ? pending.from : undefined;
}

export function clearHandOff() {
  pending = null;
}
