import type { ReactNode } from "react";

import { KohdaMark } from "@/components/common/KohdaMark";

/** A page that is one small card: an invite, or an app asking to connect. */
export function CenteredCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="relative flex min-h-full items-center justify-center overflow-hidden p-6">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60rem_40rem_at_50%_-10%,color-mix(in_oklch,var(--primary)_14%,transparent),transparent)]"
      />
      <div className="relative w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center gap-4 text-center">
          <KohdaMark className="size-11 rounded-xl" />
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        </div>
        <div className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">{children}</div>
      </div>
    </main>
  );
}
