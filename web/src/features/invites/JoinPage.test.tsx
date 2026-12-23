import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { JoinPage } from "@/features/invites/JoinPage";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const INFO = {
  workspaceName: "Team",
  email: "ben@example.test",
  role: "member",
  invitedBy: "Ann Lee",
  expiresAt: "2030-01-05T00:00:00Z",
};
const me = (email: string) =>
  http.get(api("/auth/me"), () =>
    HttpResponse.json({ user: { id: "usr_1", email, name: "Ben", avatarUrl: null }, workspaces: [] }),
  );
const routes = [
  { path: "/join/:token", element: <JoinPage /> },
  { path: "/w/:id", element: <p>workspace page</p> },
];

describe("JoinPage", () => {
  it("asks a signed-out person to sign in, coming back to the invite", async () => {
    server.use(http.get(api("/invites/tok-123"), () => HttpResponse.json(INFO)));
    renderAt("/join/tok-123", routes);
    expect(await screen.findByRole("heading", { name: "Join Team" })).toBeInTheDocument();
    expect(screen.getByText(/Ann Lee invited/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /sign in to accept/i })).toHaveAttribute(
      "href",
      "/sign-in?next=%2Fjoin%2Ftok-123",
    );
  });

  it("joins with the invited email and opens the workspace", async () => {
    server.use(
      me("Ben@example.test"),
      http.get(api("/invites/tok-123"), () => HttpResponse.json(INFO)),
      http.post(api("/invites/tok-123/accept"), () =>
        HttpResponse.json({ id: "wsp_1", name: "Team", role: "member", createdAt: "2026-12-01T00:00:00Z" }),
      ),
    );
    renderAt("/join/tok-123", routes);
    await userEvent.click(await screen.findByRole("button", { name: "Join Team" }));
    expect(await screen.findByText("workspace page")).toBeInTheDocument();
  });

  it("explains a wrong account and a dead link", async () => {
    server.use(
      me("other@example.test"),
      http.get(api("/invites/tok-123"), () => HttpResponse.json(INFO)),
    );
    renderAt("/join/tok-123", routes);
    expect(await screen.findByText(/This invite is for ben@example.test/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Join Team" })).not.toBeInTheDocument();

    server.use(
      http.get(api("/invites/tok-old"), () =>
        HttpResponse.json(
          { error: { code: "expired", message: "This invite has expired. Ask for a new one." } },
          { status: 410 },
        ),
      ),
    );
    renderAt("/join/tok-old", routes);
    expect(await screen.findByText("This invite has expired. Ask for a new one.")).toBeInTheDocument();
  });
});
