import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";
import { Send, Unplug } from "lucide-react";

import { errorMessage } from "@/api/errors";
import type { SlackTeam, Workspace } from "@/api/types";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { shortDate } from "@/lib/format";
import { APP_ICONS } from "@/features/connections/AppIcons";
import {
  addToSlackUrl,
  useRemoveSlackMutation,
  useSlackQuery,
  useWelcomeAgainMutation,
} from "@/features/slack/slackApi";

/** What came back from Slack (?slack=…), said once. */
const RESULTS: Record<string, (p: URLSearchParams) => string> = {
  connected: (p) =>
    `Kohda is in ${p.get("team") || "Slack"}. ${p.get("welcomed") ?? "0"} people got a welcome message.`,
  cancelled: () => "You cancelled adding Kohda to Slack.",
  expired: () => "That link expired. Try Add to Slack again.",
  error: () => "Slack didn't finish adding Kohda. Try again.",
};

function useSlackResult() {
  const [params, setParams] = useSearchParams();
  const kind = params.get("slack");
  useEffect(() => {
    if (!kind || !RESULTS[kind]) return;
    const text = RESULTS[kind](params);
    if (kind === "connected") toast.success(text);
    else toast.error(text);
    const rest = new URLSearchParams(params);
    for (const k of ["slack", "team", "welcomed"]) rest.delete(k);
    setParams(rest, { replace: true });
  }, [kind, params, setParams]);
}

/** Owners and admins: add Kohda's bot to a Slack workspace, so people can DM it or mention it there. */
export function SlackCard({ workspace }: { workspace: Workspace }) {
  useSlackResult();
  const { data, isLoading, error } = useSlackQuery(workspace.id);
  const [welcome, welcomeState] = useWelcomeAgainMutation();
  const [remove, removeState] = useRemoveSlackMutation();
  const [removing, setRemoving] = useState<SlackTeam | null>(null);

  const sendWelcome = async (team: SlackTeam) => {
    try {
      const { sent } = await welcome({ id: workspace.id, team: team.teamId! }).unwrap();
      toast.success(`Sent ${sent} welcome message${sent === 1 ? "" : "s"}.`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const confirmRemove = async () => {
    if (!removing?.teamId) return;
    try {
      await remove({ id: workspace.id, team: removing.teamId }).unwrap();
      toast.success(`Kohda left ${removing.teamName}.`);
      setRemoving(null);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <Card id="slack">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <APP_ICONS.slack className="size-4 rounded-sm" /> Slack
        </CardTitle>
        <CardDescription>
          Kohda in your Slack. Connecting Slack in Connected apps adds it for your Slack workspace too. People
          in this workspace can then DM it or mention it in a channel. It answers as them, with their own
          access, and asks before changing anything.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading && <Skeleton className="h-10 w-full" />}
        {error && <p className="text-sm text-destructive">{errorMessage(error)}</p>}
        {data && (
          <>
            {data.workspaces.length > 0 && (
              <ul className="divide-y rounded-md border">
                {data.workspaces.map((t) => (
                  <li
                    key={t.teamId ?? "hand"}
                    className="flex flex-wrap items-center justify-between gap-2 p-3"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{t.teamName}</p>
                      <p className="text-xs text-muted-foreground">
                        {t.byHand
                          ? "Set in the server settings"
                          : `Added by ${t.installedBy ?? "someone who left"}${t.createdAt ? `, ${shortDate(t.createdAt)}` : ""}${
                              t.welcomed ? ` · ${t.welcomed} welcomed` : ""
                            }`}
                      </p>
                    </div>
                    {!t.byHand && (
                      <div className="flex gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => sendWelcome(t)}
                          disabled={welcomeState.isLoading}
                        >
                          <Send className="size-4" aria-hidden /> Welcome again
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => setRemoving(t)}>
                          <Unplug className="size-4" aria-hidden /> Remove
                        </Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {data.canConnect ? (
              <Button asChild>
                <a href={addToSlackUrl(workspace.id)}>
                  <APP_ICONS.slack className="size-4 rounded-sm" /> Add to Slack
                </a>
              </Button>
            ) : (
              <p className="text-sm text-muted-foreground">
                Slack isn't set up on this Kohda yet. The server needs the Slack app's keys.
              </p>
            )}
            <details className="text-xs text-muted-foreground">
              <summary className="cursor-pointer">The Slack app's settings (for developers)</summary>
              <dl className="mt-2 space-y-1 break-all">
                <dt className="font-medium text-foreground">Event Subscriptions, Request URL</dt>
                <dd>{data.eventsUrl}</dd>
                <dt className="font-medium text-foreground">Interactivity, Request URL</dt>
                <dd>{data.actionsUrl}</dd>
                <dt className="font-medium text-foreground">Slash command /kohda, Request URL</dt>
                <dd>{data.commandsUrl}</dd>
                <dt className="font-medium text-foreground">OAuth redirect URL</dt>
                <dd>{data.redirectUri}</dd>
              </dl>
            </details>
          </>
        )}
      </CardContent>
      <ConfirmDialog
        open={Boolean(removing)}
        title={`Remove Kohda from ${removing?.teamName ?? "Slack"}?`}
        description="The bot stops answering there. You can add it again later."
        confirmLabel="Remove"
        busy={removeState.isLoading}
        onConfirm={confirmRemove}
        onOpenChange={(open) => !open && setRemoving(null)}
      />
    </Card>
  );
}
