import { STARTER_IDEAS, type PromptIdea } from "@/features/home/promptIdeas";
import { cn } from "@/lib/utils";

type Props = {
  onPick: (prompt: string) => void;
  disabled?: boolean;
  ideas?: PromptIdea[];
  className?: string;
};

/** Tappable prompt ideas: picking one asks it right away. */
export function PromptIdeas({ onPick, disabled, ideas = STARTER_IDEAS, className }: Props) {
  return (
    <ul className={cn("grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3", className)}>
      {ideas.map(({ icon: Icon, title, prompt }) => (
        <li key={title}>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(prompt)}
            className="group flex h-full w-full flex-col gap-2 rounded-xl border bg-card p-3.5 text-left transition-colors outline-none hover:border-primary/40 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
          >
            <Icon className="size-4 text-primary" aria-hidden />
            <span className="text-sm font-medium">{title}</span>
            {prompt !== title && (
              <span className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">{prompt}</span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}
