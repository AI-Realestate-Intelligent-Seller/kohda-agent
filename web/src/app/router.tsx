import type { ComponentType } from "react";
import { createBrowserRouter, Outlet, RouterProvider } from "react-router";

import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { AppShell } from "@/components/layout/AppShell";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { SignInPage } from "@/features/auth/SignInPage";
import { HomeRedirect } from "@/features/workspaces/HomeRedirect";
import { WorkspaceRoute } from "@/features/workspaces/WorkspaceRoute";
import { NotFoundPage } from "@/pages/NotFoundPage";

// Pages load on first visit (their own chunks), so sign-in and the shell come up fast.
const page =
  <T,>(load: () => Promise<T>, pick: (m: T) => ComponentType) =>
  async () => ({
    Component: pick(await load()),
  });

const chatPage = page(
  () => import("@/features/chat/ChatPage"),
  (m) => m.ChatPage,
);

const router = createBrowserRouter([
  {
    // Shown while the first page's chunk loads.
    HydrateFallback: () => <FullPageSpinner label="Loading" />,
    element: <Outlet />,
    children: [
      { path: "/sign-in", element: <SignInPage /> },
      {
        path: "/join/:token",
        lazy: page(
          () => import("@/features/invites/JoinPage"),
          (m) => m.JoinPage,
        ),
      },
      {
        element: <RequireAuth />,
        children: [
          { index: true, element: <HomeRedirect /> },
          {
            path: "welcome",
            lazy: page(
              () => import("@/features/workspaces/WelcomePage"),
              (m) => m.WelcomePage,
            ),
          },
          {
            path: "w/:workspaceId",
            element: <WorkspaceRoute />,
            children: [
              {
                element: <AppShell />,
                children: [
                  {
                    index: true,
                    lazy: page(
                      () => import("@/features/home/HomePage"),
                      (m) => m.HomePage,
                    ),
                  },
                  { path: "chat", lazy: chatPage },
                  { path: "chat/:threadId", lazy: chatPage },
                  {
                    path: "settings",
                    lazy: page(
                      () => import("@/features/settings/SettingsPage"),
                      (m) => m.SettingsPage,
                    ),
                  },
                ],
              },
            ],
          },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
