import type { PendingChange } from "@/api/types";
import { Button } from "@/components/ui/button";

type Props = { changes: PendingChange[]; busy: boolean; onConfirm: () => void; onCancel: () => void };

/** A change Kohda proposed: nothing happens until the person taps Confirm. */
export function ConfirmCard({ changes, busy, onConfirm, onCancel }: Props) {
  return (
    <section
      aria-label="Change waiting for your OK"
      className="rounded-xl border bg-card p-4 shadow-sm sm:ml-10"
    >
      <p className="mb-3 text-xs font-medium tracking-wide text-muted-foreground uppercase">
        Waiting for your OK
      </p>
      <ul className="space-y-3">
        {changes.map((c) => (
          <li key={c.id}>
            <p className="text-sm font-medium">{c.label}</p>
            <p className="mt-0.5 text-sm text-muted-foreground">{c.summary}</p>
            {!!c.fields.length && (
              <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
                {c.fields.map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-muted-foreground">{k}</dt>
                    <dd className="break-words">{v}</dd>
                  </div>
                ))}
              </dl>
            )}
          </li>
        ))}
      </ul>
      <div className="mt-4 flex gap-2">
        <Button size="sm" onClick={onConfirm} disabled={busy}>
          Confirm
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </section>
  );
}
