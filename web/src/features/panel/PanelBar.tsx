import { Maximize2, Minimize2, Minus } from "lucide-react";
import { type ReactNode, useSyncExternalStore } from "react";

import { KohdaFace } from "@/components/kohda/KohdaFace";
import { Button } from "@/components/ui/button";
import { panelView, tellPage, watchPanel } from "@/lib/panel";

/** The chat panel's top bar inside an app: its name, bigger or smaller, and minimize (back to the chat button). */
export function PanelBar({ title, children }: { title: string; children?: ReactNode }) {
  const view = useSyncExternalStore(watchPanel, panelView);
  const button =
    "text-(--panel-on-header,inherit) hover:bg-white/15 hover:text-(--panel-on-header,inherit) dark:hover:bg-white/15";
  return (
    <header className="flex h-12 shrink-0 items-center gap-1 border-b bg-(--panel-header,var(--sidebar)) px-3 text-(--panel-on-header,inherit)">
      {children}
      <span className="kohda-alive mr-1 shrink-0 text-[0.95rem] leading-none">
        <KohdaFace />
      </span>
      <span className="min-w-0 flex-1 truncate text-sm font-semibold">{title}</span>
      {!view?.phone && (
        <Button
          variant="ghost"
          size="icon"
          className={button}
          aria-label={view?.maximized ? "Make the chat smaller" : "Maximize the chat"}
          onClick={() => tellPage({ type: "kohda:maximize", maximized: !view?.maximized })}
        >
          {view?.maximized ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
        </Button>
      )}
      <Button
        variant="ghost"
        size="icon"
        className={button}
        aria-label="Minimize the chat"
        onClick={() => tellPage({ type: "kohda:minimize" })}
      >
        <Minus className="size-4" />
      </Button>
    </header>
  );
}
