import { Eye, Loader2, Square } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { QuestionsForm } from "@/features/chat/QuestionsForm";
import {
  type CodingTask,
  useApproveCodingTaskMutation,
  useAskCodingChangesMutation,
  useBuildCodingTaskMutation,
  useCancelCodingTaskMutation,
  useChangeCodingPlanMutation,
  useRejectCodingTaskMutation,
} from "@/features/coding/codingApi";

/** What an owner or admin can do with a task now. Merging and rejecting ask once more: they can't be undone here. */
export function TaskActions({
  task,
  args,
}: {
  task: CodingTask;
  args: { workspaceId: string; projectId: string; taskId: string };
}) {
  const [text, setText] = useState("");
  const [mode, setMode] = useState<"plan" | "changes" | "approve" | "reject" | null>(null);
  const [build, b] = useBuildCodingTaskMutation();
  const [replan, p] = useChangeCodingPlanMutation();
  const [changes, c] = useAskCodingChangesMutation();
  const [approve, a] = useApproveCodingTaskMutation();
  const [reject, r] = useRejectCodingTaskMutation();
  const [cancel, x] = useCancelCodingTaskMutation();
  const busy = b.isLoading || p.isLoading || c.isLoading || a.isLoading || r.isLoading || x.isLoading;
  const run = async (fn: () => Promise<unknown>, done?: string) => {
    try {
      const after = (await fn()) as CodingTask | undefined;
      if (mode === "approve" && after?.status === "building")
        toast.info(
          "Newer code clashes with this work. Kohda is solving the conflict, then you approve again.",
        );
      else if (done) toast.success(done);
      setMode(null);
      setText("");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const open = task.status === "plan_ready" ? (task.questions ?? []) : [];

  if (mode === "approve" || mode === "reject") {
    const merging = mode === "approve";
    return (
      <div
        ref={(el) => el?.scrollIntoView?.({ block: "nearest" })}
        className="scroll-mb-6 space-y-2 rounded-md border p-3"
        role="group"
        aria-label="Are you sure?"
      >
        <p>
          {merging
            ? `This merges the work into ${task.baseBranch}. If your host deploys that branch, it goes live.`
            : "This closes the pull request and deletes its branch. The work is gone."}
        </p>
        <div className="flex gap-2">
          <Button
            size="sm"
            variant={merging ? "default" : "destructive"}
            disabled={busy}
            onClick={() =>
              run(() => (merging ? approve(args) : reject(args)).unwrap(), merging ? "Merged" : "Rejected")
            }
          >
            {busy && <Loader2 className="size-4 animate-spin" />}
            {merging ? "Yes, merge it" : "Yes, reject it"}
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setMode(null)}>
            Back
          </Button>
        </div>
      </div>
    );
  }
  if (mode) {
    return (
      <div className="space-y-2">
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={3}
          autoFocus
          aria-label={mode === "plan" ? "What should change in the plan" : "What should be different"}
          placeholder={
            mode === "plan" ? "What should change? The rest of the plan stays." : "What should be different?"
          }
        />
        <div className="flex gap-2">
          <Button
            size="sm"
            disabled={busy || text.trim().length < 3}
            onClick={() =>
              run(() =>
                mode === "plan"
                  ? replan({ ...args, body: { change: text } }).unwrap()
                  : changes({ ...args, body: { text } }).unwrap(),
              )
            }
          >
            Send
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setMode(null)}>
            Back
          </Button>
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap gap-2">
      {!!open.length && (
        <div className="w-full">
          <p className="text-sm">Before it builds, the AI wants to know:</p>
          <QuestionsForm
            key={open.join()}
            questions={open.map((question) => ({ question }))}
            busy={busy}
            onSend={(answers) =>
              run(() =>
                replan({
                  ...args,
                  body: { answers: open.map((question, i) => ({ question, answer: answers[i] })) },
                }).unwrap(),
              )
            }
            skip={{
              label: "Build with its assumptions",
              onSkip: () => void run(() => build(args).unwrap()),
            }}
          />
        </div>
      )}
      {task.status === "plan_ready" && (
        <>
          {!open.length && (
            <Button size="sm" disabled={busy} onClick={() => run(() => build(args).unwrap())}>
              Build it
            </Button>
          )}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setMode("plan")}>
            Change the plan
          </Button>
        </>
      )}
      {task.status === "ready" && (
        <>
          <Button size="sm" disabled={busy} onClick={() => setMode("approve")}>
            Approve and merge
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setMode("changes")}>
            Ask for changes
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setMode("reject")}>
            Reject
          </Button>
        </>
      )}
      {(task.status === "planning" || task.status === "plan_ready" || task.status === "building") && (
        <Button
          size="sm"
          variant={task.status === "plan_ready" ? "ghost" : "outline"}
          disabled={busy}
          onClick={() => run(() => cancel(args).unwrap(), "Stopped")}
        >
          {task.status === "plan_ready" ? (
            "Cancel task"
          ) : (
            <>
              <Square className="size-3 fill-current" aria-hidden /> Stop this task
            </>
          )}
        </Button>
      )}
    </div>
  );
}

export function PreviewLink({ preview }: { preview?: CodingTask["preview"] }) {
  if (!preview || preview.state === "unknown") return null;
  if (preview.state === "ready" && preview.url)
    return (
      <Button size="sm" variant="outline" asChild>
        <a href={preview.url} target="_blank" rel="noreferrer">
          <Eye className="size-4" /> Open preview
        </a>
      </Button>
    );
  const text =
    preview.state === "building"
      ? "Preview building…"
      : preview.state === "failed"
        ? "The preview deploy failed"
        : "This project has no preview deploys";
  return <span className="text-muted-foreground">{text}</span>;
}
