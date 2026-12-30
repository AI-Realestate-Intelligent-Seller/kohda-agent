import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { Connection } from "@/api/types";
import { useConnectionsQuery, useConnectLinkMutation } from "@/features/connections/connectionsApi";

/** Connecting from an app's chat panel, in a sign-in window of its own: the list, and which one is opening. */
export function useConnectApp(workspaceId: string) {
  const list = useConnectionsQuery(workspaceId);
  const [link] = useConnectLinkMutation();
  const [busy, setBusy] = useState<string | null>(null);
  const { refetch, isUninitialized } = list;
  // Back from the sign-in window (its own message can be lost when Google closes it off).
  const again = useCallback(() => {
    if (!isUninitialized) void refetch();
  }, [refetch, isUninitialized]);
  useEffect(() => {
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [again]);

  const connect = async (app: Connection) => {
    // Opened by the tap itself: a window opened after waiting for the address is blocked as a pop-up.
    const popup = window.open("", "kohda-connect", "popup,width=520,height=700");
    if (!popup)
      return void toast.error("Your browser blocked the sign-in window. Allow pop-ups, then try again.");
    setBusy(app.provider);
    try {
      const { url } = await link({ id: workspaceId, provider: app.provider }).unwrap();
      popup.location.href = new URL(url, window.location.href).href;
    } catch (e) {
      popup.close();
      toast.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };
  return { apps: list.data, loading: list.isLoading, error: list.error, retry: again, busy, connect };
}
