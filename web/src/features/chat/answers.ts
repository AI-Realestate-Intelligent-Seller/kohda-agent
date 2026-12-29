import type { AskedQuestion } from "@/api/types";

/** The answers as the person's next message (Slack writes them the same way: slack/blocks.py answers_said). */
export function answersText(questions: AskedQuestion[], answers: string[]): string {
  if (questions.length === 1) return answers[0] ?? "";
  return questions
    .map((q, i) => `${q.question}\n${answers[i] || "(no answer: use your best assumption)"}`)
    .join("\n\n");
}
