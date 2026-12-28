import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { firstSteps } from "@/features/onboarding/questions";
import { WelcomePage } from "@/features/onboarding/WelcomePage";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const me = (workspaces: unknown[], termsAccepted = true) =>
  server.use(
    http.get(api("/auth/me"), () =>
      HttpResponse.json({
        user: {
          id: "u",
          email: "z@example.test",
          name: "Zoe Khan",
          avatarUrl: null,
          onboarded: false,
          termsAccepted,
        },
        workspaces,
      }),
    ),
  );

describe("WelcomePage", () => {
  it("asks step by step and sends every answer", { timeout: 20_000 }, async () => {
    me([], false);
    let sent: unknown;
    server.use(
      http.post(api("/onboarding"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ workspaceId: "wsp_1" });
      }),
    );
    renderAt("/welcome", [{ path: "/welcome", element: <WelcomePage /> }]);
    const user = userEvent.setup();
    const click = (name: string | RegExp) => user.click(screen.getByRole("button", { name }));
    expect(await screen.findByRole("heading", { name: "Welcome, Zoe" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled(); // the terms
    await user.click(screen.getByRole("checkbox"));
    await click("Founder or owner");
    await click(/I don't code/);
    await click("Continue");
    await click("Real estate");
    await click("Continue");
    await click("Leads and customers");
    await user.type(screen.getByLabelText(/most of your time/i), "Calls");
    await click("Continue");
    await click("Lofty");
    await user.type(screen.getByLabelText("Another app"), "Canva");
    await click("Continue");
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled(); // a name first
    await user.type(screen.getByLabelText("Workspace name"), "Zoe Homes");
    await click("2–5");
    await click("Continue");
    expect(screen.getByText("Connect Lofty")).toBeInTheDocument();
    expect(screen.getByText("Invite your team")).toBeInTheDocument();
    await click("Open Kohda");
    await waitFor(() =>
      expect(sent).toEqual({
        about: {
          role: "Founder or owner",
          coding: "none",
          industry: "Real estate",
          goals: ["Leads and customers"],
          timeSink: "Calls",
          tools: ["Lofty", "Canva"],
        },
        workspaceName: "Zoe Homes",
        teamSize: "2-5",
        acceptTerms: true,
      }),
    );
  });

  it("skips the workspace for someone an invite brought in", async () => {
    me([{ id: "wsp_1", name: "Team", role: "member", createdAt: "2026-12-28T00:00:00Z" }]);
    renderAt("/welcome", [{ path: "/welcome", element: <WelcomePage /> }]);
    expect(await screen.findByText("Step 1 of 5")).toBeInTheDocument();
  });

  it("puts GitHub and the app first for people who build, four steps at most", () => {
    const steps = firstSteps(
      { goals: ["Build or change an app", "Email and calendar"], tools: ["Slack", "Google Drive"] },
      "6-20",
    );
    expect(steps.map((s) => s.title)).toEqual([
      "Connect GitHub",
      "Add your app",
      "Connect Slack",
      "Invite your team",
    ]);
  });
});
