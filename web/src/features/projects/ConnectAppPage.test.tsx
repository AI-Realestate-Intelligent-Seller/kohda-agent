import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { ConnectAppPage } from "@/features/projects/ConnectAppPage";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const at = (over: Record<string, string> = {}) =>
  `/connect-app?${new URLSearchParams({
    name: "SpaceMatch Hub",
    app: "https://hub.example.test",
    callback: "https://hub.example.test/api/v1/kohda-connect/callback",
    state: "state-1234",
    challenge: "a".repeat(64),
    ...over,
  })}`;
const routes = [{ path: "/connect-app", element: <ConnectAppPage /> }];
const ws = (id: string, name: string, role: string) => ({
  id,
  name,
  role,
  createdAt: "2026-12-01T00:00:00Z",
});
const left = vi.fn();

beforeEach(() => {
  left.mockReset();
  vi.stubGlobal("location", { ...window.location, assign: left });
});
afterEach(() => vi.unstubAllGlobals());

it("connects the app to a workspace the person manages, then goes back to the app", async () => {
  let sent: unknown;
  server.use(
    http.get(api("/workspaces"), () =>
      HttpResponse.json([ws("wsp_1", "Someone else's", "member"), ws("wsp_2", "Our team", "owner")]),
    ),
    http.post(api("/workspaces/wsp_2/apps/connect"), async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json({ redirect: "https://hub.example.test/back?code=1" });
    }),
  );
  renderAt(at(), routes);
  expect(await screen.findByLabelText("Workspace")).toHaveValue("wsp_2");
  expect(screen.queryByRole("option", { name: "Someone else's" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Connect SpaceMatch Hub" }));
  await waitFor(() => expect(left).toHaveBeenCalledWith("https://hub.example.test/back?code=1"));
  expect(sent).toEqual({
    name: "SpaceMatch Hub",
    appUrl: "https://hub.example.test",
    callback: "https://hub.example.test/api/v1/kohda-connect/callback",
    state: "state-1234",
    challenge: "a".repeat(64),
  });
});

it("makes one workspace when there is none, even when connecting has to be tried again", async () => {
  let made = 0;
  let tries = 0;
  server.use(
    http.get(api("/workspaces"), () =>
      HttpResponse.json(made ? [ws("wsp_9", "SpaceMatch Hub", "owner")] : []),
    ),
    http.post(api("/workspaces"), () => {
      made++;
      return HttpResponse.json(ws("wsp_9", "SpaceMatch Hub", "owner"), { status: 201 });
    }),
    http.post(api("/workspaces/wsp_9/apps/connect"), () =>
      ++tries === 1
        ? HttpResponse.json({ error: { code: "x", message: "Please try again." } }, { status: 503 })
        : HttpResponse.json({ redirect: "https://hub.example.test/back" }),
    ),
  );
  renderAt(at(), routes);
  await userEvent.click(await screen.findByRole("button", { name: "Connect SpaceMatch Hub" }));
  expect(await screen.findByText("Please try again.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Connect SpaceMatch Hub" }));
  await waitFor(() => expect(left).toHaveBeenCalledWith("https://hub.example.test/back"));
  expect(made).toBe(1);
});

it("refuses a link that would send the answer somewhere else", () => {
  server.use(http.get(api("/workspaces"), () => HttpResponse.json([])));
  renderAt(at({ callback: "https://evil.example.test/x" }), routes);
  expect(screen.getByRole("heading", { name: "This link can't be used" })).toBeInTheDocument();
});

it("cancel goes back to the app and says so", async () => {
  server.use(http.get(api("/workspaces"), () => HttpResponse.json([ws("wsp_2", "Our team", "owner")])));
  renderAt(at(), routes);
  await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  expect(left).toHaveBeenCalledWith(
    "https://hub.example.test/api/v1/kohda-connect/callback?error=cancelled&state=state-1234",
  );
});
