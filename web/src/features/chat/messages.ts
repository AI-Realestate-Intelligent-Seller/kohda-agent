import type { Message } from "@/api/types";

/**
 * A turn where Kohda only proposed a change (a Confirm card) or called tools without writing anything: there's
 * nothing to draw, and after Confirm the answer is written as its own block.
 */
export function isEmptyAnswer(m: Message): boolean {
  return (
    m.role === "assistant" &&
    !m.text.trim() &&
    !m.steps.length &&
    !m.images?.length &&
    !m.files?.length &&
    !m.sources?.length &&
    !m.buttons?.length &&
    !m.codingTasks?.length &&
    !m.coding?.length
  );
}

/** Which answer shows each coding task's live card: only the last one about it, so a task is on screen once. */
export function codingCards(messages: Message[]): Map<number, number[]> {
  const last = new Map<number, number>();
  messages.forEach((m, i) => {
    if (m.role === "assistant") m.codingTasks?.forEach((n) => last.set(n, i));
  });
  const cards = new Map<number, number[]>();
  for (const [n, i] of last) cards.set(i, [...(cards.get(i) ?? []), n]);
  return cards;
}
