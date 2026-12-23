import { useParams } from "react-router";

import type { Workspace } from "@/api/types";
import { useMeQuery } from "@/features/auth/authApi";

/** The workspace in the URL, as one of the signed-in person's workspaces (undefined = not theirs). */
export function useWorkspace(): Workspace | undefined {
  const { workspaceId } = useParams();
  const { data } = useMeQuery();
  return data?.workspaces.find((w) => w.id === workspaceId);
}

/** For pages inside WorkspaceRoute, where the workspace is known to exist. */
export function useCurrentWorkspace(): Workspace {
  const ws = useWorkspace();
  if (!ws) throw new Error("useCurrentWorkspace outside a workspace route");
  return ws;
}
