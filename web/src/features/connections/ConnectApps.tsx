import { Check, Loader2, Plug } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useLocation } from "react-router";

import { errorMessage } from "@/api/errors";
import type { Connection } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { APP_ICONS } from "@/features/connections/AppIcons";
import { connectUrl, useConnectionsQuery } from "@/features/connections/connectionsApi";
import { KeyForm } from "@/features/connections/KeyForm";
import { OrgAccess } from "@/features/connections/OrgAccess";
import { useConnectApp } from "@/features/connections/useConnectApp";
import { panelState } from "@/lib/panel";
import { cn } from "@/lib/utils";

const GROUPS: { title: string; apps: string[] }[] = [
  {
    title: "Email, calendar and files",
    apps: [
      "gmail",
      "google_calendar",
      "google_drive",
      "outlook_mail",
      "outlook_calendar",
      "onedrive",
      "slack",
    ],
  },
  { title: "Leads, deals and mail", apps: ["followupboss", "lofty", "dotloop", "lob"] },
  { title: "Code and data", apps: ["github", "supabase", "firebase"] },
];

/** Every app under its heading. One this list doesn't know yet still shows, under "Other apps". */
function grouped(all: Connection[]) {
  const ready = all.filter((c) => c.kind !== "soon");
  const known = GROUPS.flatMap((g) => g.apps);
  return [
    ...GROUPS.map((g) => ({ title: g.title, apps: ready.filter((c) => g.apps.includes(c.provider)) })),
    { title: "Other apps", apps: ready.filter((c) => !known.includes(c.provider)) },
    { title: "Coming soon", apps: all.filter((c) => c.kind === "soon") },
  ].filter((g) => g.apps.length);
}

/** The Connect apps button: it opens the full list inside the chat, where each app is connected one by one. */
export function ConnectApps({ workspaceId, className }: { workspaceId: string; className?: string }) {
  const { data: apps, isLoading } = useConnectionsQuery(workspaceId);
  if (apps && !apps.some((c) => c.available || c.account)) return null; // nothing is set up on this Kohda

  const connected = apps?.filter((c) => c.account).length ?? 0;
  const broken = apps?.filter((c) => c.reconnect).length ?? 0;

  return (
    <ConnectAppsSheet workspaceId={workspaceId}>
      <SheetTrigger asChild>
        <Button size="sm" disabled={isLoading} className={className}>
          <Plug className="size-4" aria-hidden /> Connect apps
          {broken ? (
            <Badge variant="destructive">{broken} to reconnect</Badge>
          ) : connected ? (
            <Badge variant="secondary">{connected} connected</Badge>
          ) : null}
        </Button>
      </SheetTrigger>
    </ConnectAppsSheet>
  );
}

type SheetProps = {
  workspaceId: string;
  /** The app to go to at once (Home's first steps): its row is marked, and its key form open if it needs one. */
  app?: string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** Its button (SheetTrigger), unless `open` is set from outside. */
  children?: ReactNode;
};

/** The window with every app. Connecting comes back to the page it was opened on. */
export function ConnectAppsSheet({ workspaceId, app, open, onOpenChange, children }: SheetProps) {
  const { apps, error, retry, busy, connect } = useConnectApp(workspaceId);
  const goToApp = (event: Event) => {
    const row = (event.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>("[data-picked]");
    if (!row) return;
    event.preventDefault(); // instead of the list's first button
    row.scrollIntoView?.({ block: "center" });
    (row.querySelector<HTMLElement>("input") ?? row.querySelector<HTMLElement>("a, button"))?.focus({
      preventScroll: true,
    });
  };
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      {children}
      <SheetContent className="w-full gap-0 sm:max-w-md" onOpenAutoFocus={goToApp}>
        <SheetHeader className="border-b pr-12">
          <SheetTitle>Connect apps</SheetTitle>
          <SheetDescription>
            Only you can use them here. Kohda asks before it changes anything.
          </SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-4">
          {apps ? (
            grouped(apps).map((g) => (
              <section key={g.title} aria-label={g.title}>
                <h3 className="text-xs font-medium text-muted-foreground">{g.title}</h3>
                <ul className="mt-1 divide-y">
                  {g.apps.map((c) => (
                    <AppRow
                      key={c.provider}
                      app={c}
                      picked={c.provider === app}
                      workspaceId={workspaceId}
                      busy={busy === c.provider}
                      onConnect={() => void connect(c)}
                    />
                  ))}
                </ul>
              </section>
            ))
          ) : (
            <div role="alert" className="space-y-3 text-sm">
              <p>{errorMessage(error)}</p>
              <Button size="sm" variant="outline" onClick={retry}>
                Try again
              </Button>
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function AppRow({
  app,
  picked,
  workspaceId,
  busy,
  onConnect,
}: {
  app: Connection;
  picked: boolean;
  workspaceId: string;
  busy: boolean;
  onConnect: () => void;
}) {
  const { pathname, search } = useLocation();
  const [typing, setTyping] = useState(picked && app.kind === "key" && app.available); // pasting its API key
  const Icon = APP_ICONS[app.provider];
  const soon = app.kind === "soon";
  const done = !!app.account && !app.reconnect;
  const says = app.reconnect ? "Reconnect" : "Connect";
  const name = done
    ? `${app.several ? "Add another" : "Change"} ${app.label} account`
    : `${says} ${app.label}`;

  // Connected: signing in again adds another account, or for an app that holds one, puts it in the old one's place.
  const again = app.several ? "Add account" : "Change account";
  const label = done ? again : says;
  const look = done ? "ghost" : "outline";

  let action;
  if (soon || (done && (!app.available || app.kind === "key"))) action = null;
  else if (!app.available)
    action = <span className="shrink-0 text-xs text-muted-foreground">Not set up yet</span>;
  else if (app.kind === "key")
    action = (
      <Button
        size="sm"
        variant="outline"
        aria-expanded={typing}
        aria-label={typing ? `Cancel ${app.label}` : name}
        onClick={() => setTyping(!typing)}
      >
        {typing ? "Cancel" : says}
      </Button>
    );
  else if (panelState())
    // No cookie inside another app's page: the sign-in gets a window of its own.
    action = (
      <Button size="sm" variant={look} disabled={busy} aria-label={name} onClick={onConnect}>
        {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
        {label}
      </Button>
    );
  else
    action = (
      <Button asChild size="sm" variant={look}>
        <a href={connectUrl(app.provider, workspaceId, pathname + search)} aria-label={name}>
          {label}
        </a>
      </Button>
    );

  return (
    <li data-picked={picked || undefined} className={cn("py-3", picked && "-mx-2 rounded-lg bg-accent px-2")}>
      <div className="flex items-center gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-lg border bg-background">
          <Icon className="size-6" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">{app.label}</p>
          {done ? (
            <p className="flex items-center gap-1 text-xs text-primary">
              <Check className="size-3.5 shrink-0" aria-hidden />
              <span className="sr-only">Connected as</span>
              <span className="truncate" title={app.accounts.map((a) => a.account).join(", ")}>
                {app.accounts.length > 1 ? `${app.accounts.length} accounts connected` : app.account}
              </span>
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">
              {app.reconnect ? "Kohda can no longer reach it" : app.what}
            </p>
          )}
        </div>
        {action}
      </div>
      <OrgAccess app={app} className="mt-2 pl-12" />
      {typing && !done && <KeyForm app={app} workspaceId={workspaceId} onDone={() => setTyping(false)} />}
    </li>
  );
}
