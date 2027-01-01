import type { ReactNode } from "react";

import { KohdaMark } from "@/components/common/KohdaMark";
import { LegalLinks } from "@/features/legal/LegalPage";

type Props = { title: string; text?: ReactNode; children: ReactNode; footer?: ReactNode };

/** The page around signing in, signing up and choosing a new password. */
export function AuthShell({ title, text, children, footer }: Props) {
  return (
    <main className="relative flex min-h-full items-center justify-center overflow-hidden p-6">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60rem_40rem_at_50%_-10%,color-mix(in_oklch,var(--primary)_14%,transparent),transparent)]"
      />
      <div className="relative w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-4 text-center">
          <KohdaMark className="size-11 rounded-xl" />
          <div className="space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
            {text && <p className="text-sm text-muted-foreground">{text}</p>}
          </div>
        </div>
        <div className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">{children}</div>
        {footer && <div className="mt-6 text-center text-sm text-muted-foreground">{footer}</div>}
        <div className="mt-6 flex justify-center">
          <LegalLinks />
        </div>
      </div>
    </main>
  );
}
