import type { ComponentType } from "react";
import { createBrowserRouter, Outlet, RouterProvider } from "react-router";

import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { AppShell } from "@/components/layout/AppShell";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { ForgotPasswordPage } from "@/features/auth/ForgotPasswordPage";
import { SignInPage } from "@/features/auth/SignInPage";
import { SignUpPage } from "@/features/auth/SignUpPage";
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
      { path: "/sign-up", element: <SignUpPage /> },
      { path: "/forgot-password", element: <ForgotPasswordPage /> },
      {
        path: "/terms",
        lazy: page(
          () => import("@/features/legal/TermsPage"),
          (m) => m.TermsPage,
        ),
      },
      {
        path: "/privacy",
        lazy: page(
          () => import("@/features/legal/PrivacyPage"),
          (m) => m.PrivacyPage,
        ),
      },
      // the chat panel inside an onboarded app (an iframe from its script tag), and its Connect popup's last page
      {
        path: "/panel/connected",
        lazy: page(
          () => import("@/features/panel/PanelPage"),
          (m) => m.PanelConnectedPage,
        ),
      },
      {
        path: "/panel/:publicId",
        lazy: page(
          () => import("@/features/panel/PanelPage"),
          (m) => m.PanelPage,
        ),
      },
      // the chat for a public website's visitors: nobody signs in
      {
        path: "/visit/:publicId",
        lazy: page(
          () => import("@/features/visitors/VisitPage"),
          (m) => m.VisitPage,
        ),
      },
      // a preview of finished work, by its one-hour link: nobody signs in
      {
        path: "/preview/:token",
        lazy: page(
          () => import("@/features/coding/PreviewPage"),
          (m) => m.PreviewPage,
        ),
      },
      // a chat's share link: read-only, and the page itself says when a sign-in is needed
      {
        path: "/share/:shareId",
        lazy: page(
          () => import("@/features/chat/SharedPage"),
          (m) => m.SharedPage,
        ),
      },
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
              () => import("@/features/onboarding/WelcomePage"),
              (m) => m.WelcomePage,
            ),
          },
          {
            // an app's server sent its admin here to connect it (no repository)
            path: "connect-app",
            lazy: page(
              () => import("@/features/projects/ConnectAppPage"),
              (m) => m.ConnectAppPage,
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
                    path: "agents",
                    lazy: page(
                      () => import("@/features/agents/AgentsPage"),
                      (m) => m.AgentsPage,
                    ),
                  },
                  {
                    path: "projects",
                    lazy: page(
                      () => import("@/features/projects/ProjectsPage"),
                      (m) => m.ProjectsPage,
                    ),
                  },
                  {
                    path: "projects/:projectId",
                    lazy: page(
                      () => import("@/features/projects/ProjectPage"),
                      (m) => m.ProjectPage,
                    ),
                  },
                  {
                    path: "analytics",
                    lazy: page(
                      () => import("@/features/analytics/AnalyticsPage"),
                      (m) => m.AnalyticsPage,
                    ),
                  },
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
