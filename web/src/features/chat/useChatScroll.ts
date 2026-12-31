import { useEffect, useLayoutEffect, useRef } from "react";

const NEAR = 80; // px from the bottom that still counts as "at the bottom"
const SETTLE_MS = 2000; // keep following this long after an answer ends (the saved answer may still be typing out)

/**
 * Scrolling for the chat, like Claude and ChatGPT:
 * - opening a chat lands at its newest message (an empty one stays at the top);
 * - sending scrolls to your message (and the "Working on your request…" under it);
 * - while Kohda answers, the view follows the text smoothly (it eases toward the bottom each frame);
 * - scrolling up to read stops the following until you come back to the bottom.
 */
export function useChatScroll({
  chatKey,
  sent,
  answering,
  still = false,
}: {
  chatKey: string;
  sent: unknown;
  answering: boolean;
  /** Opened at one message (a bookmarked answer): don't go to the newest. */
  still?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const lastTop = useRef(0);
  const until = useRef(0);

  const empty = chatKey === "new" && !sent;

  // A chat opened: jump to the end, no animation.
  useLayoutEffect(() => {
    pinned.current = !empty && !still;
    const el = ref.current;
    if (!el || still) return;
    el.scrollTop = empty ? 0 : el.scrollHeight;
  }, [chatKey, empty, still]);

  // Reading back up stops the following; reaching the bottom again starts it.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onScroll = () => {
      const fromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
      if (fromBottom < NEAR) pinned.current = true;
      else if (el.scrollTop < lastTop.current - 2) pinned.current = false; // only a person scrolls up
      lastTop.current = el.scrollTop;
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);

  // A new question: back to following, from the message just sent.
  useEffect(() => {
    if (sent) pinned.current = true;
  }, [sent]);

  // Follow while answering, and a moment after.
  useEffect(() => {
    if (!answering) until.current = performance.now() + SETTLE_MS;
    let frame = 0;
    const step = () => {
      const el = ref.current;
      if (el && pinned.current) {
        const distance = el.scrollHeight - el.clientHeight - el.scrollTop;
        if (distance > 1) {
          el.scrollTop += Math.max(1, Math.ceil(distance * 0.18));
          lastTop.current = el.scrollTop;
        }
      }
      if (answering || performance.now() < until.current) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [answering, sent]);

  return ref;
}
