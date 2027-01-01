import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useLocation } from "react-router";
import { expect, it } from "vitest";

import { AnalyticsPage } from "@/features/analytics/AnalyticsPage";
import type { CodingAnalytics } from "@/features/analytics/analyticsApi";
import { useWorkspace } from "@/features/workspaces/useWorkspace";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const me = (role: string) =>
  http.get(api("/auth/me"), () =>
    HttpResponse.json({
      user: { id: "usr_1", email: "ann@example.test", name: "Ann Lee", avatarUrl: null },
      workspaces: [{ id: "wsp_1", name: "Team", role, createdAt: "2026-12-01T00:00:00Z" }],
    }),
  );

const data: CodingAnalytics = {
  stats: {
    tasks: 2,
    merged: 1,
    byStatus: { merged: 1, ready: 1 },
    costUsd: 1.5,
    seconds: 272,
    avgCostUsd: 1.5,
    avgSeconds: 272,
  },
  projects: [{ id: "prj_1", name: "todo-app" }],
  tasks: [
    {
      id: "cod_1",
      projectId: "prj_1",
      projectName: "todo-app",
      number: 3,
      title: "Add reminders",
      status: "merged",
      createdAt: "2026-12-20T10:00:00Z",
      timeSeconds: 272,
      totalSeconds: 4000,
      costUsd: 1.5,
    },
    {
      id: "cod_2",
      projectId: "prj_1",
      projectName: "todo-app",
      number: 1,
      title: "From before",
      status: "ready",
      createdAt: "2026-11-20T10:00:00Z",
      timeSeconds: null,
      totalSeconds: null,
      costUsd: null,
    },
  ],
  total: 2,
  page: 1,
  size: 25,
};

function InWorkspace({ children }: { children: React.ReactNode }) {
  return useWorkspace() ? <>{children}</> : null;
}

function Address() {
  return <output aria-label="address">{useLocation().pathname + useLocation().search}</output>;
}

function show(role = "owner") {
  const asked: URLSearchParams[] = [];
  server.use(
    me(role),
    http.get(api("/workspaces/wsp_1/analytics/coding"), ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json(data);
    }),
  );
  renderAt("/w/wsp_1/analytics", [
    {
      path: "/w/:workspaceId/analytics",
      element: (
        <InWorkspace>
          <AnalyticsPage />
        </InWorkspace>
      ),
    },
    { path: "/w/:workspaceId/projects/:projectId", element: <Address /> },
  ]);
  return asked;
}

it("shows the totals and the tasks, with — for a task without data", async () => {
  const asked = show();
  const totals = await screen.findByRole("region", { name: "Totals" });
  expect(within(totals).getByText("Tasks performed").nextSibling).toHaveTextContent("2");
  expect(within(totals).getByText("Total cost").nextSibling).toHaveTextContent("$1.50");
  expect(within(totals).getByText("Average time per task").nextSibling).toHaveTextContent("4m 32s");
  const rows = within(screen.getByRole("region", { name: "Coding tasks" })).getAllByRole("row");
  expect(rows[1]!).toHaveTextContent("Add reminders");
  expect(rows[1]!).toHaveTextContent("Todo App");
  expect(rows[1]!).toHaveTextContent("4m 32s");
  expect(rows[2]!).toHaveTextContent("From before");
  expect(within(rows[2]!).getAllByText("—")).toHaveLength(2);
  // everything at once: no filter was sent, and none is on the page until asked for
  for (const name of ["project", "since", "until"]) expect(asked[0]!.has(name)).toBe(false);
  expect(screen.queryByLabelText("Project")).toBeNull();
});

it("sorts and filters on the server, and a row opens the task on its project", async () => {
  const asked = show();
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Cost" }));
  await waitFor(() => expect(asked.at(-1)?.get("sort")).toBe("cost"));
  expect(asked.at(-1)?.get("order")).toBe("desc");
  await user.click(screen.getByRole("button", { name: "Filters" }));
  await user.selectOptions(screen.getByLabelText("Project"), "prj_1");
  await waitFor(() => expect(asked.at(-1)?.get("project")).toBe("prj_1"));
  expect(screen.getByRole("button", { name: "Filters (1)" })).toBeInTheDocument();
  await user.click(screen.getByText("Add reminders").closest("tr")!.querySelector("td")!);
  expect(await screen.findByLabelText("address")).toHaveTextContent("/w/wsp_1/projects/prj_1?task=cod_1");
});

it("says when it can't load, and tries again", async () => {
  show();
  let broken = true;
  server.use(
    http.get(api("/workspaces/wsp_1/analytics/coding"), () =>
      broken
        ? HttpResponse.json({ error: { code: "internal", message: "Something broke." } }, { status: 500 })
        : HttpResponse.json(data),
    ),
  );
  expect(await screen.findByText(/couldn't be loaded/)).toBeInTheDocument();
  broken = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("region", { name: "Totals" })).toBeInTheDocument();
  expect(screen.queryByText(/couldn't be loaded/)).toBeNull();
});

it("is only for owners and admins", async () => {
  const asked = show("member");
  expect(
    await screen.findByText("Only the workspace's owners and admins can see analytics."),
  ).toBeInTheDocument();
  expect(asked).toHaveLength(0);
});
