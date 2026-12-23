import { useNavigate } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { useCreateWorkspaceMutation } from "@/features/workspaces/workspacesApi";

/** Creates a workspace and opens it. */
export function useCreateWorkspace(onDone?: () => void) {
  const navigate = useNavigate();
  const [create, state] = useCreateWorkspaceMutation();
  const submit = async ({ name }: { name: string }) => {
    try {
      const ws = await create({ name }).unwrap();
      onDone?.();
      navigate(`/w/${ws.id}`);
    } catch (error) {
      toast.error(errorMessage(error));
    }
  };
  return { submit, busy: state.isLoading };
}
