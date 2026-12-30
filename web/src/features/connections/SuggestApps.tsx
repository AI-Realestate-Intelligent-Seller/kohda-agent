import { Loader2 } from "lucide-react";
import { useId } from "react";
import { useLocation } from "react-router";

import type { Connection, ConnectionApp } from "@/api/types";
import { APP_ICONS } from "@/features/connections/AppIcons";
import { connectUrl } from "@/features/connections/connectionsApi";
import { useConnectApp } from "@/features/connections/useConnectApp";
import { panelState } from "@/lib/panel";
import { cn } from "@/lib/utils";

const BASIC: ConnectionApp[] = ["gmail", "google_calendar", "google_drive", "github"];

const TILE =
  "flex h-full w-full flex-col items-center gap-1.5 rounded-xl border bg-card px-1.5 py-2.5 text-center transition-colors outline-none hover:border-primary/40 hover:bg-accent/40 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

/** Under a new chat's ideas: the everyday apps this person hasn't connected yet. Gone once they have them all. */
export function SuggestApps({ workspaceId, className }: { workspaceId: string; className?: string }) {
  const { apps, busy, connect } = useConnectApp(workspaceId);
  const { pathname, search } = useLocation();
  const heading = useId();
  const inApp = !!panelState(); // no cookie in there: the sign-in gets a window of its own
  const left = BASIC.map((app) => apps?.find((c) => c.provider === app)).filter(
    (c): c is Connection => !!c && c.available && (!c.account || !!c.reconnect),
  );
  if (!left.length) return null;

  return (
    <section aria-labelledby={heading} className={cn("text-left", className)}>
      <h2 id={heading} className="text-sm font-medium">
        Connect your apps
      </h2>
      <p className="text-xs text-muted-foreground">
        Only you can use them here. Kohda asks before it changes anything.
      </p>
      <ul className="mt-2.5 grid grid-cols-4 gap-2 sm:gap-2.5">
        {left.map((c) => {
          const Icon = APP_ICONS[c.provider];
          const says = c.reconnect ? "Reconnect" : "Connect";
          const tile = {
            className: TILE,
            "aria-label": `${says} ${c.label}`,
            children: (
              <>
                {busy === c.provider ? (
                  <Loader2 className="size-5 animate-spin" aria-hidden />
                ) : (
                  <Icon className="size-5" />
                )}
                <span className="text-xs font-medium sm:text-sm">{c.label.replace("Google ", "")}</span>
                <span className="text-xs font-medium text-primary">{says}</span>
              </>
            ),
          };
          return (
            <li key={c.provider}>
              {inApp ? (
                <button
                  type="button"
                  disabled={busy === c.provider}
                  onClick={() => void connect(c)}
                  {...tile}
                />
              ) : (
                <a href={connectUrl(c.provider, workspaceId, pathname + search)} {...tile} />
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
