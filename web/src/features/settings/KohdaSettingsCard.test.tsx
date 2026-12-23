import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import type { Workspace, WorkspaceSettings } from "@/api/types";
import { KohdaSettingsCard } from "@/features/settings/KohdaSettingsCard";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const ALL_ON: WorkspaceSettings = {
  messagesPerDay: null,
  messagesPerChat: null,
  webSearch: true,
  webFetch: true,
  sandbox: true,
  images: true,
  voice: true,
};
const ws = (role: Workspace["role"]): Workspace => ({
  id: "wsp_1",
  name: "Team",
  role,
  createdAt: "2026-12-01T00:00:00Z",
});

describe("KohdaSettingsCard", () => {
  it("starts all on with no limits, and saves a change", async () => {
    let saved: WorkspaceSettings | null = null;
    server.use(
      http.get(api("/workspaces/wsp_1/settings"), () => HttpResponse.json(ALL_ON)),
      http.put(api("/workspaces/wsp_1/settings"), async ({ request }) => {
        saved = (await request.json()) as WorkspaceSettings;
        return HttpResponse.json(saved);
      }),
    );
    renderAt("/", [{ path: "/", element: <KohdaSettingsCard workspace={ws("owner")} /> }]);
    const voice = await screen.findByRole("switch", { name: "Voice" });
    expect(voice).toBeChecked();
    expect(screen.getByRole("switch", { name: "Search the web" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Make images" })).toBeChecked();
    const perDay = screen.getByLabelText("Messages per person per day");
    expect(perDay).toHaveValue("");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled(); // nothing changed yet

    await userEvent.type(perDay, "0");
    expect(screen.getByText(/1 to 10,000/)).toBeInTheDocument();
    expect(save).toBeDisabled();
    await userEvent.clear(perDay);
    await userEvent.type(perDay, "40");
    await userEvent.click(voice);
    await userEvent.click(save);
    await waitFor(() => expect(saved).not.toBeNull());
    expect(saved).toEqual({ ...ALL_ON, messagesPerDay: 40, voice: false });
  });

  it("is read-only for members", async () => {
    server.use(http.get(api("/workspaces/wsp_1/settings"), () => HttpResponse.json(ALL_ON)));
    renderAt("/", [{ path: "/", element: <KohdaSettingsCard workspace={ws("member")} /> }]);
    expect(await screen.findByRole("switch", { name: "Voice" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});
