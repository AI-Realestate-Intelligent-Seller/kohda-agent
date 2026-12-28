import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import type { SlackSetup, Workspace } from "@/api/types";
import { SlackCard } from "@/features/slack/SlackCard";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const WS: Workspace = { id: "wsp_1", name: "Team", role: "owner", createdAt: "2026-12-01T00:00:00Z" };
const SETUP: SlackSetup = {
  canConnect: true,
  redirectUri: "https://kohda.test/auth/slack/callback",
  eventsUrl: "https://kohda.test/slack/events",
  actionsUrl: "https://kohda.test/slack/actions",
  commandsUrl: "https://kohda.test/slack/commands",
  workspaces: [
    {
      teamId: "T_ONE",
      teamName: "Acme",
      installedBy: "Ann Lee",
      welcomed: 4,
      createdAt: "2026-12-20T00:00:00Z",
      byHand: false,
    },
  ],
};

describe("SlackCard", () => {
  it("lists the Slack workspaces, adds and removes one", async () => {
    let removed = "";
    server.use(
      http.get(api("/workspaces/wsp_1/slack"), () => HttpResponse.json(SETUP)),
      http.delete(api("/workspaces/wsp_1/slack/T_ONE"), () => {
        removed = "T_ONE";
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderAt("/", [{ path: "/", element: <SlackCard workspace={WS} /> }]);
    expect(await screen.findByText("Acme")).toBeInTheDocument();
    expect(screen.getByText(/Added by Ann Lee/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add to Slack" })).toHaveAttribute(
      "href",
      expect.stringContaining("/slack/install/start?workspace=wsp_1"),
    );
    expect(screen.getByText("https://kohda.test/slack/events")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(removed).toBe("T_ONE"));
  });

  it("says when Slack isn't set up", async () => {
    server.use(
      http.get(api("/workspaces/wsp_1/slack"), () =>
        HttpResponse.json({ ...SETUP, canConnect: false, workspaces: [] }),
      ),
    );
    renderAt("/", [{ path: "/", element: <SlackCard workspace={WS} /> }]);
    expect(await screen.findByText(/Slack isn't set up on this Kohda yet/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Add to Slack" })).toBeNull();
  });
});
