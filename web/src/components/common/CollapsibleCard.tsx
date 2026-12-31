import { ChevronDown } from "lucide-react";
import { type ReactNode, useId, useState } from "react";

import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";

type Props = {
  title: string;
  /** What's inside, in a few words, so it needn't be opened to know. */
  hint?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
};

/** A card that is only its title until someone opens it. Closing keeps what they typed inside. */
export function CollapsibleCard({ title, hint, defaultOpen = false, children }: Props) {
  const [open, setOpen] = useState(defaultOpen);
  const [opened, setOpened] = useState(defaultOpen); // what's inside loads the first time
  const id = useId();
  return (
    <Card className="gap-0 py-0">
      <h2>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => {
            setOpen(!open);
            setOpened(true);
          }}
          className="flex w-full items-center gap-3 rounded-xl px-6 py-4 text-left outline-none hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className="shrink-0 font-semibold">{title}</span>
          <span className="min-w-0 flex-1 truncate text-right text-sm text-muted-foreground">{hint}</span>
          <ChevronDown
            className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")}
            aria-hidden
          />
        </button>
      </h2>
      <div id={id} hidden={!open}>
        {opened && <CardContent className="pt-1 pb-6">{children}</CardContent>}
      </div>
    </Card>
  );
}
