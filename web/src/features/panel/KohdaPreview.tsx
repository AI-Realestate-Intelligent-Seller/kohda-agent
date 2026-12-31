import { type CSSProperties, useState } from "react";

import { CollapsibleCard } from "@/components/common/CollapsibleCard";
import { KohdaFace } from "@/components/kohda/KohdaFace";
import { AddChatbot } from "@/features/panel/AddChatbot";
import { OPEN, usePanelQuery } from "@/features/panel/panelApi";
import { projectName } from "@/features/projects/format";
import { type AppColours, panelLook } from "@/lib/panelColours";
import { previewName } from "@/lib/preview";

type Props = {
  workspaceId: string;
  projectId: string;
  name: string;
  colours: AppColours | null;
  canManage: boolean;
};

/** Right after onboarding: Kohda as it will look in the app, working, and the button that puts it there. */
export function KohdaPreview({ workspaceId, projectId, name, colours, canManage }: Props) {
  const panel = usePanelQuery({ workspaceId, projectId });
  const [look] = useState(() =>
    panelLook(colours, window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false),
  );
  const adding = !!panel.data?.install && OPEN.includes(panel.data.install.status);
  const bar: CSSProperties = {
    background: look.vars["--panel-header"] ?? "var(--sidebar)",
    color: look.vars["--panel-on-header"] ?? "inherit",
  };
  return (
    <CollapsibleCard
      title="Preview Kohda"
      hint={!panel.data?.enabled ? "Try it here" : panel.data.notLive ? "Not live yet" : "Live in your app"}
      defaultOpen
    >
      <div className="space-y-4 text-sm">
        <p className="text-muted-foreground">
          This is Kohda in {projectName(name)}'s colours. Ask it something: it answers from the code. Inside
          your app it can also look things up and make changes for the person signed in. Chats you start here
          are kept in your chats.
        </p>
        {canManage && panel.data?.approved && (!panel.data.enabled || panel.data.missing || adding) && (
          <>
            {panel.data.missing && (
              <p>
                The branch this project is on now doesn't have the chatbot. If your app runs that branch, add
                it there too.
              </p>
            )}
            <AddChatbot workspaceId={workspaceId} projectId={projectId} data={panel.data} />
          </>
        )}
        {panel.data?.enabled && panel.data.notLive && (
          <p role="status" className="rounded-md border p-3">
            The chatbot is merged, but your app doesn't run the new code yet, so it doesn't show there.{" "}
            {panel.data.notLive} Deploy the newest code of every repo of this app, its server too.
          </p>
        )}
        {canManage && panel.data && !panel.data.approved && !panel.data.enabled && (
          <p className="rounded-md border p-3">
            To put Kohda in your app, press <strong>Looks right</strong> below first. Then "Add the chatbot"
            shows here.
          </p>
        )}
        <div className="mx-auto flex h-[640px] max-h-[80vh] w-full max-w-[480px] flex-col overflow-hidden rounded-xl border shadow-lg">
          <div className="flex h-12 shrink-0 items-center gap-2 px-3" style={bar}>
            <span className="kohda-alive text-[0.95rem] leading-none" aria-hidden>
              <KohdaFace />
            </span>
            <span className="truncate font-semibold">{projectName(name)}</span>
          </div>
          <iframe
            title="Kohda preview"
            name={previewName(colours)}
            src={`/w/${encodeURIComponent(workspaceId)}/chat?project=${encodeURIComponent(projectId)}`}
            className="min-h-0 w-full flex-1 border-0"
            allow="microphone; autoplay"
          />
        </div>
      </div>
    </CollapsibleCard>
  );
}
