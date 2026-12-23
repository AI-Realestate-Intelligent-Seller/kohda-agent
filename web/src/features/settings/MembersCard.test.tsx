import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import type { Workspace } from "@/api/types";
import { MembersCard } from "@/features/settings/MembersCard";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const ANN = { id: "usr_ann", email: "ann@example.test", name: "Ann Lee", avatarUrl: null };
const BEN = { id: "usr_ben", email: "ben@example.test", name: "Ben Ray", avatarUrl: null };
const owner: Workspace = { id: "wsp_1", name: "Team", role: "owner", createdAt: "2026-12-01T00:00:00Z" };
const OPEN = {
  id: "inv_1",
  email: "cy@example.test",
  role: "member",
  invitedBy: "Ann Lee",
  createdAt: "2026-12-20T00:00:00Z",
  expiresAt: "2030-01-05T00:00:00Z",
};

it("invites by email, shows the link when email is off, and lists who is waiting", async () => {
  let invites = [OPEN];
  server.use(
    http.get(api("/auth/me"), () => HttpResponse.json({ user: ANN, workspaces: [owner] })),
    http.get(api("/workspaces/wsp_1/members"), () =>
      HttpResponse.json([
        { ...ANN, role: "owner", joinedAt: "2026-12-01T00:00:00Z" },
        { ...BEN, role: "member", joinedAt: "2026-12-02T00:00:00Z" },
      ]),
    ),
    http.get(api("/workspaces/wsp_1/invites"), () => HttpResponse.json(invites)),
    http.post(api("/workspaces/wsp_1/invites"), async ({ request }) => {
      const body = (await request.json()) as { email: string; role: string };
      const invite = { ...OPEN, id: "inv_2", email: body.email, role: body.role };
      invites = [invite, ...invites];
      return HttpResponse.json(
        { invite, emailed: false, link: "http://web.test/join/tok-xyz" },
        { status: 201 },
      );
    }),
  );
  renderAt("/", [{ path: "/", element: <MembersCard workspace={owner} /> }]);
  expect(await screen.findByText("Ben Ray")).toBeInTheDocument();
  expect(await screen.findByText("cy@example.test")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Options for Ben Ray" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Options for Ann Lee" })).not.toBeInTheDocument(); // the owner

  await userEvent.type(screen.getByLabelText("Email address"), "not an email");
  await userEvent.click(screen.getByRole("button", { name: "Invite" }));
  expect(await screen.findByText(/doesn't look like an email/)).toBeInTheDocument();

  await userEvent.clear(screen.getByLabelText("Email address"));
  await userEvent.type(screen.getByLabelText("Email address"), "dee@example.test");
  await userEvent.selectOptions(screen.getByLabelText("Role"), "admin");
  await userEvent.click(screen.getByRole("button", { name: "Invite" }));
  expect(await screen.findByText("http://web.test/join/tok-xyz")).toBeInTheDocument();
  expect(await screen.findByText("dee@example.test")).toBeInTheDocument();
});
