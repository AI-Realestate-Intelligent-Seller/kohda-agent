import { Loader2 } from "lucide-react";
import { useId, useState } from "react";

import type { AskedQuestion } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

type Props = {
  questions: AskedQuestion[];
  busy?: boolean;
  /** One answer per question, in order; "" for the ones left empty. */
  onSend: (answers: string[]) => void;
  /** A button for going on without answering. */
  skip?: { label: string; onSkip: () => void };
};

/** A box for each question Kohda (or a coding plan) has. Likely answers can be tapped; any of several may stay empty. */
export function QuestionsForm({ questions, busy, onSend, skip }: Props) {
  const id = useId();
  const [answers, setAnswers] = useState<string[]>(() => questions.map(() => ""));
  const set = (i: number, text: string) => setAnswers((was) => was.map((a, n) => (n === i ? text : a)));
  const ready = answers.some((a) => a.trim());
  return (
    <form
      className="mt-3 space-y-4 rounded-xl border bg-background p-3.5"
      aria-label="Kohda's questions"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready && !busy) onSend(answers.map((a) => a.trim()));
      }}
    >
      {questions.map((q, i) => (
        <div key={`${i}-${q.question}`} className="space-y-2">
          <label htmlFor={`${id}-${i}`} className="block text-sm font-medium">
            {questions.length > 1 && <span className="text-muted-foreground">{i + 1}. </span>}
            {q.question}
          </label>
          {!!q.options?.length && (
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Likely answers">
              {q.options.map((o) => (
                <button
                  key={o}
                  type="button"
                  disabled={busy}
                  aria-pressed={answers[i] === o}
                  onClick={() => set(i, answers[i] === o ? "" : o)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-left text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                    answers[i] === o ? "border-primary bg-primary/10 font-medium" : "hover:bg-accent",
                  )}
                >
                  {o}
                </button>
              ))}
            </div>
          )}
          <Textarea
            id={`${id}-${i}`}
            rows={2}
            maxLength={3000}
            value={answers[i]}
            disabled={busy}
            placeholder="Your answer"
            onChange={(e) => set(i, e.target.value)}
          />
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={busy || !ready}>
          {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
          {questions.length > 1 ? "Send answers" : "Send"}
        </Button>
        {skip && (
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={skip.onSkip}>
            {skip.label}
          </Button>
        )}
      </div>
    </form>
  );
}
