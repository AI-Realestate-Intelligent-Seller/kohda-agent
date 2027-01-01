import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";

import { CodingCard } from "@/features/coding/CodingCard";
import { type CodingTask, pollEvery } from "@/features/coding/codingApi";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const task: CodingTask = {
  id: "cod_1",
  projectId: "p1",
  number: 3,
  title: "Make the header blue",
  details: "",
  status: "ready",
  baseBranch: "main",
  branch: "kohda/task-3",
  plan: "Change one colour.",
  summary: "The header is blue now.",
  log: [{ at: "2026-12-28T10:00:00Z", text: "Reading the code" }],
  headSha: "abc",
  prNumber: 7,
  prUrl: "https://github.com/acme/todo/pull/7",
  mergedSha: null,
  costUsd: 0.4,
  timeSeconds: 272,
  totalSeconds: 900,
  error: null,
  canDecide: true,
  createdAt: "2026-12-28T10:00:00Z",
  updatedAt: "2026-12-28T10:05:00Z",
  checks: { state: "passed" },
  preview: { state: "ready", pages: 2 },
};
const path = "/workspaces/w1/projects/p1/coding/3";

function show(first: Partial<CodingTask>) {
  let now = { ...task, ...first };
  const posts: string[] = [];
  server.use(
    http.get(api(path), () => HttpResponse.json(now)),
    http.post(api(`${path}/preview`), () =>
      HttpResponse.json({ url: "https://kohda.test/preview/abc", expiresAt: "2026-12-28T11:00:00Z" }),
    ),
    http.post(api(`${path}/:action`), ({ params }) => {
      posts.push(String(params.action));
      now = { ...now, status: params.action === "approve" ? "merged" : "building" };
      return HttpResponse.json(now);
    }),
  );
  renderAt("/", [{ path: "/", element: <CodingCard workspaceId="w1" projectId="p1" number={3} /> }]);
  return posts;
}

it("opens the preview and merges after one more yes", async () => {
  const posts = show({});
  const user = userEvent.setup();
  const tab = { location: { href: "" }, close: vi.fn() };
  vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  await user.click(await screen.findByRole("button", { name: "Open preview" }));
  await waitFor(() => expect(tab.location.href).toBe("https://kohda.test/preview/abc"));
  await user.click(screen.getByRole("button", { name: "Approve and merge" }));
  expect(posts).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Yes, merge it" }));
  expect(await screen.findByText(/Merged into main/)).toBeInTheDocument();
  expect(posts).toEqual(["approve"]);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("shows the plan with Build it, then the work as it goes", async () => {
  const posts = show({ status: "plan_ready", summary: null, prUrl: null, preview: undefined });
  expect(await screen.findByText("Change one colour.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Build it" }));
  expect(await screen.findByText("Building it…")).toBeInTheDocument();
  expect(screen.getByText("Reading the code")).toBeInTheDocument();
  expect(posts).toEqual(["build"]);
});

it("gives a member the progress without the buttons", async () => {
  show({ canDecide: false });
  expect(await screen.findByText(/Built\./)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve and merge" })).not.toBeInTheDocument();
});

it("keeps asking only while something can still change", () => {
  expect(pollEvery({ ...task, status: "building" })).toBe(3000);
  expect(pollEvery(task)).toBe(0);
  expect(pollEvery({ ...task, checks: { state: "waiting" } })).toBe(10_000);
  expect(pollEvery({ ...task, status: "plan_ready" })).toBe(0);
});

it("answers the plan's questions, or changes the plan, in a text box", async () => {
  const bodies: unknown[] = [];
  const now = { ...task, status: "plan_ready" as const, questions: ["Email or text?", "What time?"] };
  server.use(
    http.get(api(path), () => HttpResponse.json(now)),
    http.post(api(`${path}/plan`), async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(now);
    }),
  );
  renderAt("/", [{ path: "/", element: <CodingCard workspaceId="w1" projectId="p1" number={3} /> }]);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText(/Email or text/), "Text");
  expect(screen.queryByRole("button", { name: "Build it" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Send answers" }));
  expect(bodies[0]).toEqual({
    answers: [
      { question: "Email or text?", answer: "Text" },
      { question: "What time?", answer: "" },
    ],
  });
  await user.click(await screen.findByRole("button", { name: "Change the plan" }));
  await user.type(screen.getByLabelText("What should change in the plan"), "Text them too");
  await user.click(screen.getByRole("button", { name: "Send" }));
  await vi.waitFor(() => expect(bodies[1]).toEqual({ change: "Text them too" }));
});
