import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { DeleteProject, RemovalProgress } from "@/features/projects/DeleteProject";
import type { Project, Removal } from "@/features/projects/types";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const base = "/workspaces/w1/projects/p1";
const project = { id: "p1", name: "shop", kind: "repo" } as Project;
const page = (
  <>
    <RemovalProgress workspaceId="w1" projectId="p1" />
    <DeleteProject workspaceId="w1" project={project} open onOpenChange={() => {}} />
  </>
);
const show = () =>
  renderAt("/", [
    { path: "/", element: page },
    { path: "/w/:id/projects", element: <p>All projects</p> },
  ]);

function serve(chatbot: boolean) {
  const calls: string[] = [];
  let now: Removal = { chatbot, task: null };
  let approved = false;
  server.use(
    http.get(api(`${base}/removal`), () => HttpResponse.json(now)),
    http.post(api(`${base}/removal`), () => {
      calls.push("remove");
      const task = { taskId: "cod_1", number: 2, status: "ready", error: null, updatedAt: "2026-12-31" };
      now = { chatbot, task };
      return HttpResponse.json(now, { status: 201 });
    }),
    http.delete(api(base), () => {
      calls.push("delete");
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(api(`${base}/coding/cod_1`), () =>
      approved
        ? HttpResponse.json({ error: { code: "not_found", message: "No such project." } }, { status: 404 })
        : HttpResponse.json({ id: "cod_1", status: "ready", baseBranch: "main", endsProject: true, log: [] }),
    ),
    http.post(api(`${base}/coding/cod_1/approve`), () => {
      calls.push("approve");
      approved = true;
      return HttpResponse.json({ id: "cod_1", status: "merged" });
    }),
  );
  return calls;
}

it("takes the chatbot out of the code first, and leaves once that is approved", async () => {
  const calls = serve(true);
  show();
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  expect(await screen.findByLabelText("Remove the chatbot from my code first")).toBeChecked();
  await user.click(screen.getByRole("button", { name: "Remove the chatbot" }));
  // the test keeps the dialog open, so what's behind it is hidden from screen readers
  await user.click(await screen.findByRole("button", { name: "Approve and merge", hidden: true }));
  expect(screen.getByText(/everything Kohda kept of it is deleted/)).toBeInTheDocument();
  expect(calls).toEqual(["remove"]);
  await user.click(screen.getByRole("button", { name: "Yes, merge and delete", hidden: true }));
  expect(await screen.findByText("All projects")).toBeInTheDocument();
  expect(calls).toEqual(["remove", "approve"]);
});

it("deletes at once without it", async () => {
  const calls = serve(true);
  show();
  const user = userEvent.setup();
  await user.click(await screen.findByLabelText("Remove the chatbot from my code first"));
  expect(screen.getByText(/its button still shows/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Delete project" }));
  expect(await screen.findByText("All projects")).toBeInTheDocument();
  expect(calls).toEqual(["delete"]);
});

it("doesn't offer it when there is no chatbot", async () => {
  serve(false);
  show();
  await waitFor(() => expect(screen.getByRole("button", { name: "Delete project" })).toBeEnabled());
  expect(screen.queryByLabelText(/Remove the chatbot/)).toBeNull();
});
