import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, expect, it } from "vitest";

import type { Workspace } from "@/api/types";
import { FirstSteps } from "@/features/onboarding/FirstSteps";
import { renderAt } from "@/test/render";
import { server } from "@/test/server";

const app = (provider: string, label: string, kind = "oauth") => ({
  kind,
  available: true,
  what: "",
  help: "",
  accounts: [],
  account: null,
  provider,
  label,
});

beforeEach(() => {
  server.use(
    http.get("*/workspaces/w1/connections", () =>
      HttpResponse.json([app("gmail", "Gmail"), app("github", "GitHub"), app("lofty", "Lofty", "key")]),
    ),
    http.get("*/workspaces/w1/projects", () => HttpResponse.json([])),
    http.get("*/workspaces/w1/members", () => HttpResponse.json([])),
  );
  const workspace = { id: "w1", name: "Acme", role: "owner" } as Workspace;
  renderAt("/w/w1", [
    {
      path: "/w/w1",
      element: (
        <FirstSteps workspace={workspace} about={{ tools: ["Gmail", "Lofty"] }} onOnboardRepo={() => {}} />
      ),
    },
  ]);
});

it("connects an app in a window on Home, which comes back to Home", async () => {
  await userEvent.click(await screen.findByRole("button", { name: "Connect Gmail" }));
  const gmail = within(await screen.findByRole("dialog")).getByRole("link", { name: "Connect Gmail" });
  expect(gmail).toHaveFocus();
  expect(gmail).toHaveAttribute("href", expect.stringContaining(`next=${encodeURIComponent("/w/w1")}`));
});

it("opens the key form of an app that needs one", async () => {
  await userEvent.click(await screen.findByRole("button", { name: "Connect Lofty" }));
  const inputs = (await screen.findByRole("dialog")).querySelectorAll("input");
  expect(inputs[0]).toHaveFocus();
});
