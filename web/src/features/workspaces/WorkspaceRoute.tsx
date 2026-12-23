import { useEffect } from "react";
import { Navigate, Outlet } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { useWorkspace } from "@/features/workspaces/useWorkspace";
import { workspaceForgotten, workspaceOpened } from "@/features/workspaces/workspaceSlice";

/** /w/:workspaceId: only the person's own workspaces open; anything else goes back home. */
export function WorkspaceRoute() {
  const dispatch = useAppDispatch();
  const workspace = useWorkspace();
  useEffect(() => {
    dispatch(workspace ? workspaceOpened(workspace.id) : workspaceForgotten());
  }, [dispatch, workspace]);
  if (!workspace) return <Navigate to="/" replace />;
  return <Outlet />;
}
