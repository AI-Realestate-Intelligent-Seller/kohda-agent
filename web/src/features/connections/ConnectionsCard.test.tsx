import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import type { Connection, Workspace } from "@/api/types";
import { ConnectionsCard } from "@/features/connections/ConnectionsCard";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const ws: Workspace = { id: "wsp_1", name: "Team", role: "member", createdAt: "2026-12-01T00:00:00Z" };
const gmail: Connection = {
  provider: "gmail",
  group: "google",
  kind: "oauth",
  help: "",
  label: "Gmail",
  what: "Search and read your email; write drafts (never sends)",
  available: true,
  account: "ann@gmail.test",
  connectedAt: "2026-12-23T00:00:00Z",
  several: true,
  accounts: [{ account: "ann@gmail.test", default: true, connectedAt: "2026-12-23T00:00:00Z" }],
};
const calendar: Connection = {
  provider: "google_calendar",
  group: "google",
  kind: "oauth",
  help: "",
  label: "Google Calendar",
  what: "See your events; add one after you confirm",
  available: true,
  account: null,
  connectedAt: null,
  several: false,
  accounts: [],
};
const github: Connection = {
  provider: "github",
  group: "github",
  kind: "oauth",
  help: "",
  label: "GitHub",
  what: "your repositories (read-only)",
  available: true,
  account: null,
  connectedAt: null,
  several: false,
  accounts: [],
};

it("lists each app on its own, connects one, and disconnects one without the others", async () => {
  let list = [gmail, calendar, github];
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json(list)),
    http.delete(api("/workspaces/wsp_1/connections/gmail"), () => {
      list = [{ ...gmail, account: null, connectedAt: null, accounts: [] }, calendar, github];
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  expect(await screen.findByText(/Connected as ann@gmail.test/)).toBeInTheDocument();
  expect(screen.getByText("Gmail")).toBeInTheDocument();
  expect(screen.getByText("Google Calendar")).toBeInTheDocument();
  expect(screen.getByText("See your events; add one after you confirm")).toBeInTheDocument();
  expect(screen.getAllByRole("link", { name: "Connect" })[0]).toHaveAttribute(
    "href",
    "http://localhost:3000/api/connections/google_calendar/start?workspace=wsp_1&next=%2Fw%2Fwsp_1%2Fsettings",
  );
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  expect(await screen.findByText(/Your other Google apps and accounts stay connected/)).toBeInTheDocument();
  await userEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
  expect(await screen.findAllByRole("link", { name: "Connect" })).toHaveLength(3);
});

it("adds a second Gmail account, changes the default, and disconnects one of the two", async () => {
  const at = "2026-12-23T00:00:00Z";
  const show = (...accounts: string[]): Connection => ({
    ...gmail,
    account: accounts[0] ?? null,
    accounts: accounts.map((account, i) => ({ account, default: i === 0, connectedAt: at })),
  });
  let now = show("ann@work.test", "ann@home.test");
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json([now])),
    http.put(api("/workspaces/wsp_1/connections/gmail/default"), async ({ request }) => {
      expect(await request.json()).toEqual({ account: "ann@home.test" });
      now = show("ann@home.test", "ann@work.test");
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete(api("/workspaces/wsp_1/connections/gmail"), ({ request }) => {
      expect(new URL(request.url).searchParams.get("account")).toBe("ann@work.test");
      now = show("ann@home.test");
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  expect(await screen.findByText("2 accounts connected")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Add another Gmail account" })).toHaveAttribute(
    "href",
    expect.stringContaining("/connections/gmail/start"),
  );
  await userEvent.click(screen.getByRole("button", { name: "Make ann@home.test the default for Gmail" }));
  await userEvent.click(await screen.findByRole("button", { name: "Disconnect ann@work.test from Gmail" }));
  expect(await screen.findByText("Disconnect ann@work.test from Gmail?")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  expect(await screen.findByText("Connected as ann@home.test")).toBeInTheDocument();
});

it("connects Follow Up Boss with a key (opened from the chat's ?connect=) and lists the rest as coming soon", async () => {
  const fub: Connection = {
    provider: "followupboss",
    group: "followupboss",
    kind: "key",
    help: "In Follow Up Boss: Admin › API › Create API Key. Paste it here.",
    label: "Follow Up Boss",
    what: "Your leads, notes and tasks; add a lead after you confirm",
    available: true,
    account: null,
    connectedAt: null,
    several: false,
    accounts: [],
  };
  const canva: Connection = {
    provider: "canva",
    group: "canva",
    kind: "soon",
    help: "",
    label: "Canva",
    what: "Flyers and social posts",
    available: false,
    account: null,
    connectedAt: null,
    several: false,
    accounts: [],
  };
  let list = [fub, canva];
  const sent: string[] = [];
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json(list)),
    http.post(api("/workspaces/wsp_1/connections/followupboss"), async ({ request }) => {
      const { key } = (await request.json()) as { key: string };
      sent.push(key);
      if (key !== "good-key-123")
        return HttpResponse.json(
          { error: { code: "key_rejected", message: "Follow Up Boss didn't accept that API key." } },
          { status: 400 },
        );
      list = [{ ...fub, account: "ann@fub.test" }, canva];
      return HttpResponse.json({ provider: "followupboss", account: "ann@fub.test" });
    }),
  );
  renderAt("/?connect=followupboss", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  const box = await screen.findByLabelText(/Admin › API/);
  const soon = screen.getByRole("region", { name: "Coming soon" });
  expect(soon).toHaveTextContent("Canva");
  expect(soon).toHaveTextContent("Soon");
  expect(screen.queryByRole("link", { name: "Connect" })).not.toBeInTheDocument();

  await userEvent.type(box, "wrong-key-1");
  await userEvent.click(screen.getByRole("button", { name: "Connect & verify" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("didn't accept");
  await userEvent.clear(box);
  await userEvent.type(box, "good-key-123");
  await userEvent.click(screen.getByRole("button", { name: "Connect & verify" }));
  expect(await screen.findByText("Connected as ann@fub.test")).toBeInTheDocument();
  expect(sent).toEqual(["wrong-key-1", "good-key-123"]);
});
