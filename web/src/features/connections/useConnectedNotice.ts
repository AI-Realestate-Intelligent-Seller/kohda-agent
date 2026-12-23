import { useEffect } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { baseApi } from "@/api/baseApi";
import type { ConnectionApp } from "@/api/types";
import { APP_LABELS } from "@/features/connections/AppIcons";

/** Back from Google or GitHub (?connected=gmail or ?connect_error=…): say how it went, then tidy the address. */
export function useConnectedNotice(workspaceId: string) {
  const [params, setParams] = useSearchParams();
  const dispatch = useAppDispatch();
  const connected = params.get("connected");
  const failed = params.get("connect_error");
  useEffect(() => {
    if (!connected && !failed) return;
    if (connected) {
      toast.success(`${APP_LABELS[connected as ConnectionApp] ?? connected} connected. Ask Kohda about it.`);
      dispatch(baseApi.util.invalidateTags([{ type: "Connections", id: workspaceId }]));
    } else if (failed) toast.error(failed);
    const rest = new URLSearchParams(params);
    rest.delete("connected");
    rest.delete("connect_error");
    setParams(rest, { replace: true });
  }, [connected, failed, params, setParams, dispatch, workspaceId]);
}
