import { STARTER_IDEAS, type PromptIdea } from "@/features/home/promptIdeas";
import { cn } from "@/lib/utils";

type Props = {
  onPick: (prompt: string) => void;
  disabled?: boolean;
  ideas?: PromptIdea[];
  className?: string;
};

/** Tappable prompt ideas, three in a row (also in an app's narrow chat panel): picking one asks it right away. */
export function PromptIdeas({ onPick, disabled, ideas = STARTER_IDEAS, className }: Props) {
  return (
    <ul className={cn("grid grid-cols-3 gap-2 sm:gap-2.5", className)}>
      {ideas.map(({ icon: Icon, title, prompt }) => (
        <li key={title}>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(prompt)}
            className="group flex h-full w-full flex-col gap-2 rounded-xl border bg-card p-2.5 text-left break-words transition-colors outline-none hover:border-primary/40 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 sm:p-3.5"
          >
            <Icon className="size-4 text-primary" aria-hidden />
            <span className="text-xs font-medium sm:text-sm">{title}</span>
            {prompt !== title && (
              <span className="hidden text-xs leading-relaxed text-muted-foreground sm:line-clamp-2">
                {prompt}
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}
