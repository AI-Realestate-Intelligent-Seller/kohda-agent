import { Check } from "lucide-react";
import { useId, useState } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

type Props = {
  legend: string;
  options: string[];
  chosen: string[];
  onChange: (chosen: string[]) => void;
  /** 1 = pick one. */
  max?: number;
  other?: string;
  labels?: Record<string, string>;
};

/** Tappable answers, one or several, with a box for anything not listed. */
export function Choices({ legend, options, chosen, onChange, max = 1, other, labels }: Props) {
  const id = useId();
  const [typed, setTyped] = useState(() => chosen.find((c) => !options.includes(c)) ?? "");
  const full = max > 1 && chosen.length >= max;
  const toggle = (o: string) => {
    if (chosen.includes(o)) return onChange(chosen.filter((c) => c !== o));
    if (max === 1) {
      setTyped("");
      return onChange([o]);
    }
    if (!full) onChange([...chosen, o]);
  };
  const type = (value: string) => {
    setTyped(value);
    const listed = max === 1 ? [] : chosen.filter((c) => options.includes(c));
    onChange(value.trim() && listed.length < max ? [...listed, value.trim()] : listed);
  };
  return (
    <fieldset className="space-y-3">
      <legend className="mb-3 text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => {
          const on = chosen.includes(o);
          return (
            <button
              key={o}
              type="button"
              aria-pressed={on}
              disabled={full && !on}
              onClick={() => toggle(o)}
              className={cn(
                "inline-flex min-h-10 items-center gap-1.5 rounded-full border px-4 text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-45",
                on ? "border-primary bg-primary/10 font-medium text-foreground" : "hover:bg-accent/60",
              )}
            >
              {on && <Check className="size-3.5 text-primary" aria-hidden />}
              {labels?.[o] ?? o}
            </button>
          );
        })}
      </div>
      {other && (
        <div className="max-w-xs space-y-1.5 pt-1">
          <Label htmlFor={id} className="text-xs text-muted-foreground">
            {other}
          </Label>
          <Input id={id} value={typed} maxLength={60} onChange={(e) => type(e.target.value)} />
        </div>
      )}
    </fieldset>
  );
}
