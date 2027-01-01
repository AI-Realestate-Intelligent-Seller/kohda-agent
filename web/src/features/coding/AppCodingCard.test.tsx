import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import type { AppCoding } from "@/api/types";
import { AppCodingCard } from "@/features/coding/AppCodingCard";
import type { BrowserCall } from "@/lib/panel";
import { renderAt } from "@/test/render";

const page = vi.hoisted(() => ({
  panel: true,
  answer: {} as Record<string, unknown>,
  calls: [] as string[],
}));
vi.mock("@/lib/panel", async (real) => ({
  ...(await real<typeof import("@/lib/panel")>()),
  inPanel: () => page.panel,
  callApp: (call: BrowserCall) => {
    page.calls.push(`${call.method} ${call.path}`);
    const found = page.answer[`${call.method} ${call.path}`];
    return Promise.resolve(
      found
        ? { status: 200, body: JSON.stringify(found) }
        : {
            status: 409,
            body: JSON.stringify({ error: { message: "This task has no preview right now." } }),
          },
    );
  },
}));

const plan: AppCoding = { kind: "plan", session: "sesn_1", file: "plan-1.md", title: "Status tabs" };
const work: AppCoding = { kind: "task", id: "t1", number: 7, title: "Status tabs" };
const task = {
  number: 7,
  title: "Status tabs",
  status: "ready",
  summary: "Listings has tabs now.",
  spentCents: 140,
  budgetCents: 500,
  preview: { state: "ready" },
};
const show = (what: AppCoding) => {
  const onReply = vi.fn();
  renderAt("/", [{ path: "/", element: <AppCodingCard work={what} onReply={onReply} busy={false} /> }]);
  return onReply;
};

beforeEach(() => {
  page.panel = true;
  page.answer = {};
  page.calls = [];
});

it("shows the finished plan and builds it through Kohda", async () => {
  page.answer["GET /coding/plans/sesn_1?file=plan-1.md"] = {
    stage: "ready",
    plan: "Add two tabs.",
    costCents: 30,
  };
  const onReply = show(plan);
  expect(await screen.findByText("Add two tabs.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Build it" }));
  expect(onReply).toHaveBeenCalledWith("Build it");
});

it("opens the preview on its own link, and asks Kohda to approve", async () => {
  page.answer["GET /coding/tasks/t1"] = task;
  page.answer["POST /coding/tasks/t1/preview"] = { url: "https://hub.test/preview/abc" };
  const onReply = show(work);
  const tab = { location: { href: "" }, close: vi.fn(), opener: {} };
  vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
  await userEvent.click(await screen.findByRole("button", { name: "Open preview" }));
  await vi.waitFor(() => expect(tab.location.href).toBe("https://hub.test/preview/abc"));
  await userEvent.click(screen.getByRole("button", { name: "Approve" }));
  expect(onReply).toHaveBeenCalledWith("Approve task #7");
});

it("says why there is no preview", async () => {
  page.answer["GET /coding/tasks/t1"] = {
    ...task,
    preview: { state: "none", note: "Only the API changed." },
  };
  show(work);
  expect(await screen.findByText("No preview: Only the API changed.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Open preview" })).toBeNull();
});

it("is only for the app's own chat", () => {
  page.panel = false;
  show(work);
  expect(screen.queryByText(/Status tabs/)).toBeNull();
  expect(page.calls).toEqual([]);
});
