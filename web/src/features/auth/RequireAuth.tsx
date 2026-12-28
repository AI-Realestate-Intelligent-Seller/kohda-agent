import { Navigate, Outlet, useLocation } from "react-router";

import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { useMeQuery } from "@/features/auth/authApi";

/** Everything behind sign-in. A 401 sends the person to /sign-in and back here afterwards. */
export function RequireAuth() {
  const location = useLocation();
  const { data, error, isLoading } = useMeQuery();
  if (isLoading) return <FullPageSpinner label="Checking your session" />;
  if (!data) {
    const unauthorized = error && "status" in error && error.status === 401;
    const next = location.pathname + location.search;
    return (
      <Navigate
        to={`/sign-in?${new URLSearchParams(unauthorized ? { next } : { next, error: "offline" })}`}
        replace
      />
    );
  }
  // New people answer the welcome questions first, then go on to where they were heading.
  if (data.user.onboarded === false && location.pathname !== "/welcome") {
    const next = location.pathname + location.search;
    return <Navigate to={next === "/" ? "/welcome" : `/welcome?${new URLSearchParams({ next })}`} replace />;
  }
  return <Outlet />;
}
