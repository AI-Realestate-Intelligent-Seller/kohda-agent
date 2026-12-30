import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { expect, it, vi } from "vitest";

import { WelcomeCard } from "@/features/panel/WelcomeCard";
import { ReadAloudProvider } from "@/features/voice/ReadAloudProvider";
import { type Reader, ReaderContext } from "@/features/voice/reader";
import { renderAt } from "@/test/render";
import { server } from "@/test/server";

// The welcome only shows in an app's chat panel.
vi.mock("@/lib/panel", async (real) => ({ ...(await real<object>()), panelState: () => ({}) }));

const welcome = {
  title: "Welcome to the Hub",
  text: "Hi Sam, I'm Kohda.",
  tour: "/home?tour=1",
  connect: ["google_calendar", "github"],
  topics: [{ label: "CMA Builder", ask: "Explain the CMA Builder" }],
};

it("says hello, connects an app in a window of its own, and explains what's tapped", async () => {
  const app = { kind: "oauth", available: true, what: "Your calendar", accounts: [] };
  server.use(
    http.get("*/workspaces/w1/connections", () =>
      HttpResponse.json([
        { ...app, provider: "google_calendar", label: "Google Calendar", account: null },
        { ...app, provider: "github", label: "GitHub", account: "sam" },
        { ...app, provider: "gmail", label: "Gmail", account: null },
      ]),
    ),
    http.post("*/workspaces/w1/connections/google_calendar/link", () =>
      HttpResponse.json({ url: "https://kohda.test/start?ticket=t" }),
    ),
  );
  const popup = { location: { href: "" }, close: vi.fn() };
  vi.spyOn(window, "open").mockReturnValue(popup as unknown as Window);
  const onTopic = vi.fn();
  const onClose = vi.fn();
  renderAt("/", [
    {
      path: "/",
      element: (
        <ReadAloudProvider workspaceId="w1">
          <WelcomeCard welcome={welcome} workspaceId="w1" onTopic={onTopic} onClose={onClose} />
        </ReadAloudProvider>
      ),
    },
  ]);
  const user = userEvent.setup();
  expect(screen.getByRole("heading", { name: "Welcome to the Hub" })).toBeInTheDocument();
  const topic = screen.getByRole("button", { name: "CMA Builder" });
  const apps = await screen.findByRole("button", { name: /^Connect apps/ });
  expect(topic.compareDocumentPosition(apps)).toBe(Node.DOCUMENT_POSITION_FOLLOWING); // suggestions come first
  await user.click(apps);
  await user.click(await screen.findByRole("button", { name: "Connect Google Calendar" }));
  await waitFor(() => expect(popup.location.href).toBe("https://kohda.test/start?ticket=t"));
  expect(screen.queryByRole("button", { name: "Connect GitHub" })).toBeNull(); // already connected
  expect(screen.getByText("Gmail")).toBeInTheDocument(); // the list has every app
  await user.click(screen.getByRole("button", { name: "Close" }));
  await user.click(screen.getByRole("button", { name: "CMA Builder" }));
  expect(onTopic).toHaveBeenCalledWith("Explain the CMA Builder");
  await user.click(screen.getByRole("button", { name: "Skip for now" }));
  expect(onClose).toHaveBeenCalled();
});

it("says its text without showing it, and going away stops the greeting but not an answer", async () => {
  server.use(http.get("*/workspaces/w1/connections", () => HttpResponse.json([])));
  const stop = vi.fn();
  let go: (next: { on?: boolean; key?: string | null }) => void = () => {};
  function Chat() {
    const [state, setState] = useState<{ on: boolean; key: string | null }>({ on: true, key: "welcome" });
    go = (next) => setState((s) => ({ ...s, ...next }));
    const reader: Reader = { available: true, speakingKey: state.key, loading: false, read: vi.fn(), stop };
    return (
      <ReaderContext.Provider value={reader}>
        {state.on && <WelcomeCard welcome={welcome} workspaceId="w1" onTopic={vi.fn()} onClose={vi.fn()} />}
      </ReaderContext.Provider>
    );
  }
  renderAt("/", [{ path: "/", element: <Chat /> }]);
  expect(await screen.findByText(welcome.text)).toHaveClass("sr-only");
  act(() => go({ key: "answer-1" }));
  act(() => go({ on: false }));
  expect(stop).not.toHaveBeenCalled(); // the answer goes on
  act(() => go({ on: true, key: "welcome" }));
  act(() => go({ on: false }));
  expect(stop).toHaveBeenCalledTimes(1);
});
