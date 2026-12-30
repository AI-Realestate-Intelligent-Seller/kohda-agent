import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";

import { SuggestApps } from "@/features/connections/SuggestApps";
import { renderAt } from "@/test/render";
import { server } from "@/test/server";

vi.mock("@/lib/panel", async (real) => ({ ...(await real<object>()), panelState: () => inPanel }));
let inPanel: object | null = null;
afterEach(() => (inPanel = null));

const app = (provider: string, label: string, more = {}) => ({
  kind: "oauth",
  available: true,
  what: "",
  accounts: [],
  account: null,
  provider,
  label,
  ...more,
});
const show = (...apps: object[]) => {
  server.use(http.get("*/workspaces/w1/connections", () => HttpResponse.json(apps)));
  renderAt("/w/w1/chat", [
    {
      path: "/w/w1/chat",
      element: (
        <>
          <SuggestApps workspaceId="w1" />
          <p>ready</p>
        </>
      ),
    },
  ]);
};

it("offers only the everyday apps that aren't connected, and comes back to the chat", async () => {
  show(
    app("github", "GitHub"),
    app("gmail", "Gmail", { account: "ann@work.test" }),
    app("google_calendar", "Google Calendar"),
    app("google_drive", "Google Drive", { available: false }),
    app("dotloop", "dotloop"),
  );
  const calendar = await screen.findByRole("link", { name: "Connect Google Calendar" });
  expect(calendar.getAttribute("href")).toContain("next=%2Fw%2Fw1%2Fchat");
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("aria-label"))).toEqual([
    "Connect Google Calendar",
    "Connect GitHub",
  ]);
});

it("offers an app again when its access ended", async () => {
  show(app("gmail", "Gmail", { account: "ann@work.test", reconnect: true }));
  expect(await screen.findByRole("link", { name: "Reconnect Gmail" })).toBeInTheDocument();
});

it("signs in through a window of its own inside an app's chat panel", async () => {
  inPanel = {};
  server.use(
    http.post("*/workspaces/w1/connections/github/link", () =>
      HttpResponse.json({ url: "https://kohda.test/start?ticket=t" }),
    ),
  );
  const popup = { location: { href: "" }, close: vi.fn() };
  vi.spyOn(window, "open").mockReturnValue(popup as unknown as Window);
  show(app("github", "GitHub"));
  await userEvent.click(await screen.findByRole("button", { name: "Connect GitHub" }));
  await waitFor(() => expect(popup.location.href).toBe("https://kohda.test/start?ticket=t"));
});
