import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";

import { MessageButtons } from "@/features/chat/MessageButtons";
import { renderAt } from "@/test/render";
import { server } from "@/test/server";

const panel = vi.hoisted(() => ({ on: true }));
vi.mock("@/lib/panel", async (original) => ({
  ...(await original<typeof import("@/lib/panel")>()),
  inPanel: () => panel.on,
}));

const button = {
  kind: "open" as const,
  label: "Connect Follow Up Boss",
  value: "/w/wsp_1/settings?connect=followupboss",
};

it("opens an API key form in the chat inside an app, never Kohda's Settings page", async () => {
  panel.on = true;
  let sent: unknown;
  server.use(
    http.get("*/workspaces/wsp_1/connections", () =>
      HttpResponse.json([
        {
          provider: "followupboss",
          kind: "key",
          label: "Follow Up Boss",
          help: "Paste your key",
          accounts: [],
        },
      ]),
    ),
    http.post("*/workspaces/wsp_1/connections/followupboss", async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json({ provider: "followupboss", account: "Ann" });
    }),
  );
  renderAt("/", [{ path: "/", element: <MessageButtons buttons={[button]} onReply={() => {}} /> }]);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Connect Follow Up Boss" }));
  await userEvent.type(await screen.findByLabelText("Paste your key"), "fka_12345678");
  await userEvent.click(screen.getByRole("button", { name: "Connect & verify" }));
  await waitFor(() => expect(sent).toEqual({ key: "fka_12345678" }));
  await waitFor(() => expect(screen.queryByLabelText("Paste your key")).not.toBeInTheDocument());
});

it("goes to Settings in Kohda's own web app", () => {
  panel.on = false;
  renderAt("/", [{ path: "/", element: <MessageButtons buttons={[button]} onReply={() => {}} /> }]);
  expect(screen.getByRole("link", { name: "Connect Follow Up Boss" })).toHaveAttribute("href", button.value);
});

it("opens an email with its address, subject and words filled in", () => {
  const email = { kind: "email" as const, label: "Open in email", value: "Hi Bob,\nsee you & Ann", subject: "A visit", to: "bob@x.test" };
  renderAt("/", [{ path: "/", element: <MessageButtons buttons={[email]} onReply={() => {}} /> }]);
  expect(screen.getByRole("link", { name: "Open in email" })).toHaveAttribute(
    "href",
    "mailto:bob%40x.test?subject=A%20visit&body=Hi%20Bob%2C%0Asee%20you%20%26%20Ann",
  );
});
