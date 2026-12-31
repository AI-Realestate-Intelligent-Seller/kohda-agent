import { ArrowLeft, Menu, X } from "lucide-react";
import { lazy, Suspense, useEffect } from "react";
import { Link, Outlet, useLocation } from "react-router";
import { toast } from "sonner";

import { baseApi } from "@/api/baseApi";
import { useAppDispatch, useAppSelector } from "@/app/hooks";
import { Sidebar } from "@/components/layout/Sidebar";
import { Button } from "@/components/ui/button";
import { Sheet, SheetClose, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { PanelBar } from "@/features/panel/PanelBar";
import { selectSidebarOpen, selectVoice, sidebarToggled } from "@/features/settings/uiSlice";
import { ReadAloudProvider } from "@/features/voice/ReadAloudProvider";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";
import { inPanel } from "@/lib/panel";
import { previewView } from "@/lib/preview";

// Voice mode (recorder, the Kohda face, captions) loads the first time someone opens it.
const VoiceChat = lazy(() => import("@/features/voice/VoiceChat").then((m) => ({ default: m.VoiceChat })));

/** Sidebar on the left (a sheet on small screens), the page on the right; one read-aloud voice for both. */
export function AppShell() {
  const dispatch = useAppDispatch();
  const open = useAppSelector(selectSidebarOpen);
  const workspace = useCurrentWorkspace();
  const { pathname } = useLocation();
  const voiceOpen = useAppSelector(selectVoice).open;

  useEffect(() => {
    dispatch(sidebarToggled(false)); // close the mobile sheet after navigating
  }, [dispatch, pathname]);

  // an app's chat panel: its Connect popup says when it's done, so the chat knows the app is connected now
  useEffect(() => {
    if (!inPanel()) return;
    const onMessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; app?: string | null; error?: string | null };
      if (event.origin !== window.location.origin || data?.type !== "kohda:connected") return;
      if (data.error) toast.error(data.error);
      else toast.success("Connected");
      dispatch(baseApi.util.invalidateTags(["Connections", "Status"]));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [dispatch]);

  const menu = (
    <Button
      variant="ghost"
      size="icon"
      className="md:hidden"
      aria-label="Open navigation"
      onClick={() => dispatch(sidebarToggled(true))}
    >
      <Menu className="size-5" />
    </Button>
  );

  if (previewView())
    return (
      <ReadAloudProvider workspaceId={workspace.id}>
        <main className="relative h-full">
          <Outlet />
          {voiceOpen && (
            <Suspense fallback={null}>
              <VoiceChat workspaceId={workspace.id} />
            </Suspense>
          )}
        </main>
      </ReadAloudProvider>
    );
  return (
    <ReadAloudProvider workspaceId={workspace.id}>
      <div className="flex h-full">
        <aside className="hidden w-68 shrink-0 border-r border-sidebar-border bg-sidebar text-sidebar-foreground md:flex">
          <Sidebar />
        </aside>
        <Sheet open={open} onOpenChange={(v) => dispatch(sidebarToggled(v))}>
          <SheetContent side="left" showCloseButton={false} className="w-72 bg-sidebar p-0">
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <Sidebar
              close={
                <SheetClose asChild>
                  <Button variant="ghost" size="icon" className="shrink-0" aria-label="Close navigation">
                    <X className="size-4" />
                  </Button>
                </SheetClose>
              }
            />
          </SheetContent>
        </Sheet>
        <div className="flex min-w-0 flex-1 flex-col">
          {inPanel() ? (
            <PanelBar title={workspace.name}>
              {menu}
              {/\/chat\/.|\/agents$/.test(pathname) && (
                <Button asChild variant="ghost" size="icon">
                  <Link to={`/w/${workspace.id}/chat`} aria-label="Back to the start">
                    <ArrowLeft className="size-5" />
                  </Link>
                </Button>
              )}
            </PanelBar>
          ) : (
            <header className="flex h-12 items-center gap-2 border-b px-3 md:hidden">
              {menu}
              <span className="truncate text-sm font-medium">{workspace.name}</span>
            </header>
          )}
          {/* Voice mode covers the page (not the sidebar), like the Hub's voice screen covers its chat. */}
          <main className="relative min-h-0 flex-1">
            <Outlet />
            {voiceOpen && (
              <Suspense fallback={null}>
                <VoiceChat workspaceId={workspace.id} />
              </Suspense>
            )}
          </main>
        </div>
      </div>
    </ReadAloudProvider>
  );
}
