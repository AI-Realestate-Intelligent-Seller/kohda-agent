import { useEffect } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { baseApi } from "@/api/baseApi";
import type { ConnectionApp } from "@/api/types";
import { APP_LABELS } from "@/features/connections/AppIcons";

/** What came with Connect Slack: Kohda's bot for that Slack workspace (?slack_bot=…). */
const SLACK_BOT: Record<string, string> = {
  added: "Slack connected, and Kohda is now in your Slack. DM it there, or ask here.",
  updated: "Slack connected. DM Kohda in Slack, or ask here.",
  elsewhere:
    "Slack connected. Kohda's bot in that Slack belongs to another Kohda workspace. To use it with this one, an owner or admin presses Add to Slack.",
};

/** Back from Google or GitHub (?connected=gmail or ?connect_error=…): say how it went, then tidy the address. */
export function useConnectedNotice(workspaceId: string) {
  const [params, setParams] = useSearchParams();
  const dispatch = useAppDispatch();
  const connected = params.get("connected");
  const failed = params.get("connect_error");
  const bot = params.get("slack_bot");
  useEffect(() => {
    if (!connected && !failed) return;
    if (connected) {
      toast.success(
        (bot && SLACK_BOT[bot]) ||
          `${APP_LABELS[connected as ConnectionApp] ?? connected} connected. Ask Kohda about it.`,
      );
      dispatch(
        baseApi.util.invalidateTags([
          { type: "Connections", id: workspaceId },
          { type: "Slack", id: workspaceId },
        ]),
      );
    } else if (failed) toast.error(failed);
    const rest = new URLSearchParams(params);
    rest.delete("connected");
    rest.delete("connect_error");
    rest.delete("slack_bot");
    setParams(rest, { replace: true });
  }, [connected, failed, bot, params, setParams, dispatch, workspaceId]);
}
