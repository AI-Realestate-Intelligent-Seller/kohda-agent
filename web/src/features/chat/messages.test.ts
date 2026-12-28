import type { Message } from "@/api/types";
import { codingCards, isEmptyAnswer } from "@/features/chat/messages";

const answer = (extra: Partial<Extract<Message, { role: "assistant" }>> = {}): Message => ({
  role: "assistant",
  text: "",
  at: "2026-12-23T10:00:00Z",
  steps: [],
  ...extra,
});

it("hides a turn that only proposed a change, and nothing else", () => {
  expect(isEmptyAnswer(answer())).toBe(true);
  expect(isEmptyAnswer(answer({ text: "  " }))).toBe(true);
  expect(isEmptyAnswer(answer({ text: "Here it is." }))).toBe(false);
  expect(isEmptyAnswer(answer({ steps: ["Searched the web"] }))).toBe(false);
  expect(isEmptyAnswer(answer({ images: [{ id: "up:1", name: "a.png", mimeType: "image/png" }] }))).toBe(
    false,
  );
  expect(isEmptyAnswer({ role: "user", text: "", at: "2026-12-23T10:00:00Z" })).toBe(false);
});

it("shows each coding task once, under the last answer about it", () => {
  const cards = codingCards([
    answer({ codingTasks: [1] }),
    answer({ codingTasks: [2] }),
    answer(),
    answer({ codingTasks: [1] }),
  ]);
  expect([...cards]).toEqual([
    [3, [1]],
    [1, [2]],
  ]);
});
