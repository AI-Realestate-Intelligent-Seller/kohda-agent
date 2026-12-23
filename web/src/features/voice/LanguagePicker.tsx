import { Languages } from "lucide-react";

import { useAppDispatch, useAppSelector } from "@/app/hooks";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { micLanguageChosen, selectMicLanguage } from "@/features/settings/uiSlice";
import { MIC_LANGUAGES, micLanguage } from "@/lib/languages";
import { cn } from "@/lib/utils";

type Props = {
  /** chip: voice mode's rounded chip with the language's name; short: the composer's small code button. */
  look?: "chip" | "short";
  disabled?: boolean;
  onChange?: () => void;
  className?: string;
};

/** "Language you speak", for the mic. Any language works on Auto; naming one helps when two sound alike. */
export function LanguagePicker({ look = "short", disabled, onChange, className }: Props) {
  const dispatch = useAppDispatch();
  const code = useAppSelector(selectMicLanguage);
  const current = micLanguage(code);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        disabled={disabled}
        aria-label={`Language you speak: ${current.name}`}
        title="Language you speak"
        className={cn(
          "inline-flex items-center justify-center gap-1.5 text-xs font-semibold text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50",
          look === "chip"
            ? "h-8 rounded-full border bg-card px-3"
            : "h-9 min-w-9 rounded-xl px-1.5 hover:bg-accent",
          className,
        )}
      >
        {look === "chip" && <Languages className="size-3.5" aria-hidden />}
        {look === "chip" ? current.name : current.short}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-80 w-56 overflow-y-auto">
        <DropdownMenuLabel className="text-xs text-muted-foreground">Language you speak</DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuRadioGroup
          value={code}
          onValueChange={(v) => {
            dispatch(micLanguageChosen(v));
            onChange?.();
          }}
        >
          {MIC_LANGUAGES.map((l) => (
            <DropdownMenuRadioItem key={l.code} value={l.code}>
              <span className="flex-1">{l.name}</span>
              {l.native && (
                <span className="text-xs text-muted-foreground" dir="auto">
                  {l.native}
                </span>
              )}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
