import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { pollEvery, useCodingTaskQuery } from "@/features/coding/codingApi";
import { PreviewLink, TaskActions } from "@/features/coding/TaskActions";
import { OPEN, type PanelSettings, useInstallPanelMutation, usePanelQuery } from "@/features/panel/panelApi";

const STEP: Record<string, string> = {
  planning: "Kohda is reading your app",
  plan_ready: "Kohda has a plan: say yes to start",
  building: "Kohda is adding the chatbot",
  ready: "The chatbot is ready: check it, then approve",
};

type Props = { workspaceId: string; projectId: string; data: PanelSettings };

/** "Add the chatbot": one click. A coding task works out everything from the repo and adds the chat button and
 * the app's sign-in check; merging it switches the panel on. Its progress and Approve are right here. */
export function AddChatbot({ workspaceId, projectId, data }: Props) {
  const [install, state] = useInstallPanelMutation();
  const [withData, setWithData] = useState(true);
  const { refetch } = usePanelQuery({ workspaceId, projectId });
  const running = data.install && OPEN.includes(data.install.status) ? data.install : null;

  const start = async () => {
    try {
      await install({ workspaceId, projectId, data: withData }).unwrap();
      toast.success("Kohda is adding the chatbot");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <section className="space-y-2 rounded-md border p-3">
      <h3 className="font-medium">Add the chatbot to your app</h3>
      {running ? (
        <Installing
          workspaceId={workspaceId}
          projectId={projectId}
          taskId={running.taskId}
          status={running.status}
          onMoved={refetch}
        />
      ) : (
        <>
          <p className="text-muted-foreground">
            One click. Kohda adds a chat button to your app's pages and connects it to your app's sign-in. You
            don't need to set anything up. You'll see what it changed and approve it.
          </p>
          <div className="flex items-start gap-2">
            <Switch id="chatbot-data" checked={withData} onCheckedChange={setWithData} />
            <div>
              <Label htmlFor="chatbot-data">Connect the app's data too</Label>
              <p className="text-xs text-muted-foreground">
                This workspace's owner and admins can then ask about the app's live data, and change it after
                Confirm. Nobody else can. Nothing to paste.
              </p>
            </div>
          </div>
          <Button size="sm" disabled={state.isLoading} onClick={start}>
            {state.isLoading && <Loader2 className="size-4 animate-spin" />} Add the chatbot
          </Button>
        </>
      )}
    </section>
  );
}

/** The task that adds it, followed live: reading it is also what moves it on. */
export function Installing({
  status,
  onMoved,
  steps = STEP,
  ...args
}: {
  steps?: Record<string, string>;
  onMoved: () => void;
  workspaceId: string;
  projectId: string;
  taskId: string;
  status: string;
}) {
  const task = useCodingTaskQuery(args);
  const t = task.data;
  useCodingTaskQuery(args, { pollingInterval: pollEvery(t), skip: !pollEvery(t) });
  const now = t?.status;
  useEffect(() => {
    if (now && now !== status) onMoved(); // merged: the chat is on; failed: the button comes back
  }, [now, status, onMoved]);
  if (task.error) return <p className="text-destructive">{errorMessage(task.error)}</p>;
  const working = !now || now === "planning" || now === "building";
  const last = t?.log?.at(-1)?.text;
  return (
    <div className="space-y-3">
      <p role="status" className="flex items-center gap-2 font-medium">
        {working && <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden />}
        {steps[now ?? status] ?? "Finishing"}
      </p>
      {working && last && <p className="text-xs break-words text-muted-foreground">{last}</p>}
      {now === "plan_ready" && t?.plan && <Words text={t.plan} />}
      {now === "ready" && t?.summary && <Words text={t.summary} />}
      {t && (
        <div className="flex flex-wrap items-center gap-3">
          <PreviewLink task={t} args={args} />
          {t.prUrl && (
            <a
              className="text-xs text-muted-foreground underline"
              href={t.prUrl}
              target="_blank"
              rel="noreferrer"
            >
              See the code
            </a>
          )}
        </div>
      )}
      {t && <TaskActions task={t} args={args} />}
    </div>
  );
}

/** Lines Kohda itself reads from the summary: nothing a person needs. */
const FOR_KOHDA = /^\W*(Site address|Contact page|Inquiry address|Inquiry body|App address)\W*:.*$\n?/gim;

const Words = ({ text }: { text: string }) => (
  <pre className="max-h-60 overflow-auto rounded-md bg-muted p-3 font-sans whitespace-pre-wrap">
    {text.replace(FOR_KOHDA, "").trim()}
  </pre>
);
