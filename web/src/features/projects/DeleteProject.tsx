import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { baseApi } from "@/api/baseApi";
import { errorMessage } from "@/api/errors";
import { useAppDispatch } from "@/app/hooks";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useCodingTaskQuery } from "@/features/coding/codingApi";
import { Installing } from "@/features/panel/AddChatbot";
import { OPEN } from "@/features/panel/panelApi";
import { projectName } from "@/features/projects/format";
import {
  useDeleteProjectMutation,
  useRemovalQuery,
  useStartRemovalMutation,
} from "@/features/projects/projectsApi";
import type { Project, Removal } from "@/features/projects/types";

type InProject = { workspaceId: string; projectId: string };

const STEPS = {
  planning: "Kohda is reading your code",
  building: "Kohda is removing the chatbot from your code",
  ready: "The chatbot is out: check it, then approve. The project is deleted after that",
};

/** "Delete project?" When the chatbot is in the project's code, Kohda offers to take it out first. */
export function DeleteProject({
  workspaceId,
  project,
  open,
  onOpenChange,
}: {
  workspaceId: string;
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const at = { workspaceId, projectId: project.id };
  const isApp = project.kind === "app";
  const navigate = useNavigate();
  const removal = useRemovalQuery(at, { skip: !open || isApp, refetchOnMountOrArgChange: true });
  const [remove, removing] = useDeleteProjectMutation();
  const [start, starting] = useStartRemovalMutation();
  const [clean, setClean] = useState(true);
  const running = !!removal.data?.task && OPEN.includes(removal.data.task.status);
  const offer = !!removal.data?.chatbot && !running;
  const first = offer && clean;

  const confirm = async () => {
    try {
      if (first) {
        const { task } = await start(at).unwrap();
        if (task?.status === "failed") throw new Error(task.error ?? "The task didn't start.");
        toast.success("Kohda is removing the chatbot from your code");
        onOpenChange(false);
      } else {
        await remove(at).unwrap();
        navigate(`/w/${workspaceId}/projects`, { replace: true });
      }
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <ConfirmDialog
      open={open}
      title={`Delete ${projectName(project.name)}?`}
      description={
        isApp
          ? "The app is disconnected: its chat stops working and Kohda forgets its skills. The app itself isn't touched."
          : `Kohda forgets this project: its profile, its copy of the code and its index. Chats about it stay, without the project. ${
              running
                ? "Kohda is still removing the chatbot from your code. If you delete the project now, the chatbot's code stays there."
                : first
                  ? "First Kohda removes the chatbot from your code. The project is deleted when you approve that change."
                  : removal.data?.chatbot
                    ? "The chatbot's code stays in your repository: its button still shows, but it stops answering."
                    : "The repository itself isn't touched."
            }`
      }
      confirmLabel={first ? "Remove the chatbot" : "Delete project"}
      busy={removing.isLoading || starting.isLoading || removal.isLoading}
      onConfirm={confirm}
      onOpenChange={onOpenChange}
    >
      {offer && (
        <div className="flex items-center gap-2">
          <Switch id="clean-code" checked={clean} onCheckedChange={setClean} />
          <Label htmlFor="clean-code">Remove the chatbot from my code first</Label>
        </div>
      )}
    </ConfirmDialog>
  );
}

/** The chatbot on its way out of the code: shown on the project's page until it is approved, rejected or cancelled. */
export function RemovalProgress(at: InProject) {
  const { data, refetch } = useRemovalQuery(at);
  const task = data?.task;
  const [day] = useState(() => Date.now() - 86_400_000); // a failure is news for a day
  if (!task) return null;
  if (!OPEN.includes(task.status) && !(task.status === "failed" && Date.parse(task.updatedAt) > day))
    return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Deleting this project</CardTitle>
      </CardHeader>
      <CardContent className="text-sm">
        {task.status === "failed" ? (
          <p>
            Kohda couldn't remove the chatbot from your code: {task.error ?? "something went wrong."} Nothing
            was deleted. Press Delete project to try again, or to delete it without this step.
          </p>
        ) : (
          <Going {...at} task={task} onMoved={() => void refetch()} />
        )}
      </CardContent>
    </Card>
  );
}

function Going({
  task,
  onMoved,
  ...at
}: InProject & { task: NonNullable<Removal["task"]>; onMoved: () => void }) {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const { error } = useCodingTaskQuery({ ...at, taskId: task.taskId });
  const gone = !!error && (error as { status?: unknown }).status === 404; // approved: it went with its project
  const { workspaceId } = at;
  useEffect(() => {
    if (!gone) return;
    toast.success("The chatbot is out of your code, and the project is deleted");
    dispatch(baseApi.util.invalidateTags([{ type: "Projects", id: workspaceId }]));
    navigate(`/w/${workspaceId}/projects`, { replace: true });
  }, [gone, workspaceId, dispatch, navigate]);
  if (gone) return null;
  return <Installing {...at} taskId={task.taskId} status={task.status} steps={STEPS} onMoved={onMoved} />;
}
