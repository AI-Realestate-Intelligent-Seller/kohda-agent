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
    !m.buttons?.length
  );
}
