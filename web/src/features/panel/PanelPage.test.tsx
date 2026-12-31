import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";

import { PanelPage } from "@/features/panel/PanelPage";
import { api, server } from "@/test/server";
import { renderAt } from "@/test/render";

const APP = "https://app.test";

afterEach(() => vi.restoreAllMocks());

/** The app's page around the iframe: a fresh token each time it's asked, as kohda-panel.js does. */
function app() {
  let n = 0;
  const parent = {
    postMessage: (msg: { type: string }) => {
      if (msg.type !== "kohda:ready") return;
      const data = { type: "kohda:token", token: `token-${++n}`, email: "ben@team.test" };
      const answer = new MessageEvent("message", { data, origin: APP });
      Object.defineProperty(answer, "source", { value: parent });
      setTimeout(() => window.dispatchEvent(answer));
    },
  };
  vi.spyOn(window, "parent", "get").mockReturnValue(parent as unknown as Window);
  vi.spyOn(window, "top", "get").mockReturnValue(parent as unknown as Window);
}

const error = (code: string, message: string) =>
  HttpResponse.json({ error: { code, message } }, { status: 403 });
const open = () =>
  renderAt("/panel/pnl_1", [
    { path: "/panel/:publicId", element: <PanelPage /> },
    { path: "/w/:ws/chat", element: <p>the chat</p> },
  ]);

it("checks a team member's email with a code, each time with a fresh token", async () => {
  app();
  const seen: Record<string, string>[] = [];
  server.use(
    http.post(api("/panel/pnl_1/session"), async ({ request }) => {
      const body = (await request.json()) as Record<string, string>;
      seen.push(body);
      if (!body.code)
        return error("confirm_email", "To check it's you, it can email a code to ben@team.test.");
      if (body.code !== "123456") return error("bad_code", "That code isn't right.");
      return HttpResponse.json({
        session: "s",
        origin: APP,
        apiBase: "",
        workspace: { id: "w1" },
        colours: null,
        promptIdeas: [],
      });
    }),
    http.post(api("/panel/pnl_1/code"), async ({ request }) => {
      seen.push((await request.json()) as Record<string, string>);
      return HttpResponse.json({ email: "ben@team.test" });
    }),
  );
  open();
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Email me a code" }));
  await user.type(await screen.findByLabelText(/6-digit code/), "999999");
  await user.click(screen.getByRole("button", { name: "Open the chat" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That code isn't right.");
  await user.clear(screen.getByLabelText(/6-digit code/));
  await user.type(screen.getByLabelText(/6-digit code/), "123456{Enter}");
  expect(await screen.findByText("the chat")).toBeInTheDocument();
  expect(new Set(seen.map((b) => b.token)).size).toBe(4);
});

it("says it's for the team only", async () => {
  app();
  server.use(
    http.post(api("/panel/pnl_1/session"), () =>
      error("team_only", "Kohda is only for this app's own team right now."),
    ),
  );
  open();
  expect(await screen.findByText(/only for this app's own team/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Email me a code" })).toBeNull();
});
