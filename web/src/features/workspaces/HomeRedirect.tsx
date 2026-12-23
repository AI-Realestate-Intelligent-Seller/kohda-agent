import { Navigate } from "react-router";

import { useAppSelector } from "@/app/hooks";
import { useMeQuery } from "@/features/auth/authApi";
import { selectLastWorkspaceId } from "@/features/workspaces/workspaceSlice";

/** "/": the last workspace they used, else their first, else the welcome page to create one. */
export function HomeRedirect() {
  const { data } = useMeQuery();
  const lastId = useAppSelector(selectLastWorkspaceId);
  const workspaces = data?.workspaces ?? [];
  const target = workspaces.find((w) => w.id === lastId) ?? workspaces[0];
  return <Navigate to={target ? `/w/${target.id}` : "/welcome"} replace />;
}
