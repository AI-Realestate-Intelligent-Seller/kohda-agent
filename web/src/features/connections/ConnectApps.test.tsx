import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";

import { ConnectApps } from "@/features/connections/ConnectApps";
import { renderAt } from "@/test/render";
import { server } from "@/test/server";

vi.mock("@/lib/panel", async (real) => ({ ...(await real<object>()), panelState: () => inPanel }));
let inPanel: object | null = null;
afterEach(() => (inPanel = null));

const app = (provider: string, label: string, more = {}) => ({
  kind: "oauth",
  available: true,
  what: "",
  help: "",
  accounts: [],
  account: null,
  provider,
  label,
  ...more,
});
const show = (...apps: object[]) => {
  server.use(http.get("*/workspaces/w1/connections", () => HttpResponse.json(apps)));
  renderAt("/w/w1/chat", [{ path: "/w/w1/chat", element: <ConnectApps workspaceId="w1" /> }]);
};
const open = async () => userEvent.click(await screen.findByRole("button", { name: /^Connect apps/ }));

it("keeps every app behind one button, in groups, and comes back to the chat", async () => {
  show(
    app("github", "GitHub", { account: "ann-hub", orgAccess: "https://github.test/orgs" }),
    app("gmail", "Gmail", { account: "ann@work.test" }),
    app("google_calendar", "Google Calendar"),
    app("google_drive", "Google Drive", { available: false }),
    app("dotloop", "dotloop"),
    app("canva", "Canva", { kind: "soon", available: false }),
  );
  expect(await screen.findByText("2 connected")).toBeInTheDocument();
  expect(screen.queryByText("Google Calendar")).toBeNull();
  await open();
  const everyday = within(screen.getByRole("region", { name: "Email, calendar and files" }));
  expect(everyday.getByText("ann@work.test")).toBeInTheDocument();
  expect(everyday.getByText("Not set up yet")).toBeInTheDocument();
  expect(everyday.getByRole("link", { name: "Connect Google Calendar" }).getAttribute("href")).toContain(
    "next=%2Fw%2Fw1%2Fchat",
  );
  expect(screen.getByRole("link", { name: "Connect dotloop" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Change GitHub account" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Choose organizations on GitHub" })).toHaveAttribute(
    "href",
    "https://github.test/orgs",
  );
  expect(within(screen.getByRole("region", { name: "Coming soon" })).getByText("Canva")).toBeInTheDocument();
});

it("says when an app's access ended, and offers it again", async () => {
  show(app("gmail", "Gmail", { account: "ann@work.test", reconnect: true }));
  expect(await screen.findByText("1 to reconnect")).toBeInTheDocument();
  await open();
  expect(screen.getByRole("link", { name: "Reconnect Gmail" })).toBeInTheDocument();
});

it("takes an API key in the list", async () => {
  show(app("lofty", "Lofty", { kind: "key", help: "Paste it here." }));
  await open();
  await userEvent.click(screen.getByRole("button", { name: "Connect Lofty" }));
  expect(screen.getByLabelText("Paste it here.")).toBeInTheDocument();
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
  await open();
  await userEvent.click(screen.getByRole("button", { name: "Connect GitHub" }));
  await waitFor(() => expect(popup.location.href).toBe("https://kohda.test/start?ticket=t"));
});
