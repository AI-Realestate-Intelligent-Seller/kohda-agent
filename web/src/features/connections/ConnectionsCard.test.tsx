import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import type { Connection, Workspace } from "@/api/types";
import { ConnectionsCard } from "@/features/connections/ConnectionsCard";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const opened = vi.hoisted(() => vi.fn());
vi.mock("@/features/connections/connectionsApi", async (original) => ({
  ...(await original<typeof import("@/features/connections/connectionsApi")>()),
  openConnect: opened,
}));

const ws: Workspace = { id: "wsp_1", name: "Team", role: "member", createdAt: "2026-12-01T00:00:00Z" };
const gmail: Connection = {
  provider: "gmail",
  group: "google",
  kind: "oauth",
  help: "",
  label: "Gmail",
  what: "Search and read your email; write drafts or send after you confirm",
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

it("connects Lob with a test key and, if they have it, a live key", async () => {
  const lob: Connection = {
    provider: "lob",
    group: "lob",
    kind: "key",
    help: "Paste your test secret key.",
    second: "Your live secret key.",
    label: "Lob",
    what: "Mail postcards and letters",
    available: true,
    account: null,
    connectedAt: null,
    several: false,
    accounts: [],
  };
  let list = [lob];
  const sent: unknown[] = [];
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json(list)),
    http.post(api("/workspaces/wsp_1/connections/lob"), async ({ request }) => {
      sent.push(await request.json());
      list = [{ ...lob, account: "Live key ending 9876" }];
      return HttpResponse.json({ provider: "lob", account: "Live key ending 9876" });
    }),
  );
  renderAt("/?connect=lob", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  await userEvent.type(await screen.findByLabelText("Paste your test secret key."), "test_abcdef1234");
  await userEvent.type(screen.getByLabelText("Your live secret key."), "live_abcdef9876");
  await userEvent.click(screen.getByRole("button", { name: "Connect & verify" }));
  expect(await screen.findByText("Connected as Live key ending 9876")).toBeInTheDocument();
  expect(sent).toEqual([{ key: "test_abcdef1234", second: "live_abcdef9876" }]);
});

const microsoftApp = (provider: Connection["provider"], label: string, what: string): Connection => ({
  provider,
  group: "microsoft",
  kind: "oauth",
  help: "",
  label,
  what,
  available: true,
  account: null,
  connectedAt: null,
  several: true,
  reconnect: false,
  accounts: [],
});
const at = "2026-12-23T00:00:00Z";
const outlook = microsoftApp(
  "outlook_mail",
  "Outlook Mail",
  "Search and read your email; write drafts or send after you confirm",
);
const outlookCalendar = microsoftApp(
  "outlook_calendar",
  "Outlook Calendar",
  "See your events; add one after you confirm",
);
const onedrive = microsoftApp("onedrive", "OneDrive", "Find, list and read your files");

it("lists Microsoft's apps in their own section, each with a switch: on connects, off disconnects after Confirm", async () => {
  let list: Connection[] = [
    gmail,
    {
      ...outlook,
      account: "ann@outlook.test",
      connectedAt: at,
      accounts: [{ account: "ann@outlook.test", default: true, connectedAt: at }],
    },
    outlookCalendar,
    {
      ...onedrive,
      account: "ann@contoso.test",
      connectedAt: at,
      reconnect: true,
      accounts: [{ account: "ann@contoso.test", default: true, connectedAt: at, reconnect: true }],
    },
  ];
  const gone: (string | null)[] = [];
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json(list)),
    http.delete(api("/workspaces/wsp_1/connections/outlook_mail"), ({ request }) => {
      gone.push(new URL(request.url).searchParams.get("account"));
      list = list.map((c) => (c.provider === "outlook_mail" ? outlook : c));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  const section = await screen.findByRole("region", { name: "Microsoft" });
  expect(section).toHaveTextContent("Connected as ann@outlook.test");
  expect(section).not.toHaveTextContent("Gmail");
  const mail = screen.getByRole("switch", { name: "Outlook Mail connected" });
  const calendarSwitch = screen.getByRole("switch", { name: "Outlook Calendar connected" });
  expect(mail).toBeChecked();
  expect(calendarSwitch).not.toBeChecked();

  // An expired connection says so, with Reconnect.
  expect(section).toHaveTextContent("Needs reconnecting: Kohda can no longer reach ann@contoso.test");
  expect(screen.getByRole("link", { name: "Reconnect" })).toHaveAttribute(
    "href",
    "http://localhost:3000/api/connections/onedrive/start?workspace=wsp_1&next=%2Fw%2Fwsp_1%2Fsettings",
  );

  // On: off to Microsoft's sign-in for that app.
  await userEvent.click(calendarSwitch);
  expect(opened).toHaveBeenCalledWith(
    "http://localhost:3000/api/connections/outlook_calendar/start?workspace=wsp_1&next=%2Fw%2Fwsp_1%2Fsettings",
  );

  // Off: asks first, then disconnects that account.
  await userEvent.click(mail);
  expect(await screen.findByText("Disconnect Outlook Mail?")).toBeInTheDocument();
  expect(screen.getByText(/Your other Microsoft apps stay connected/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  await waitFor(() =>
    expect(screen.getByRole("switch", { name: "Outlook Mail connected" })).not.toBeChecked(),
  );
  expect(gone).toEqual(["ann@outlook.test"]);
});

it("turning off a Microsoft app with several accounts disconnects them all", async () => {
  const both = ["ann@outlook.test", "ann@contoso.test"];
  let list: Connection[] = [
    {
      ...outlook,
      account: "ann@outlook.test",
      connectedAt: at,
      accounts: both.map((account, i) => ({ account, default: i === 0, connectedAt: at })),
    },
  ];
  const asked: (string | null)[] = [];
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json(list)),
    http.delete(api("/workspaces/wsp_1/connections/outlook_mail"), ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("account"));
      list = [outlook];
      return new HttpResponse(null, { status: 204 });
    }),
  );
  renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  expect(await screen.findByText("2 accounts connected")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Add another Outlook Mail account" })).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Disconnect ann@contoso.test from Outlook Mail" }),
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole("switch", { name: "Outlook Mail connected" }));
  expect(await screen.findByText(/Kohda stops using all of its accounts/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  await waitFor(() => expect(asked).toEqual([null]));
});

it("shows Microsoft's apps as not set up when Kohda has no Microsoft settings", async () => {
  server.use(
    http.get(api("/workspaces/wsp_1/connections"), () =>
      HttpResponse.json([outlook, outlookCalendar, onedrive].map((c) => ({ ...c, available: false }))),
    ),
  );
  renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  const section = await screen.findByRole("region", { name: "Microsoft" });
  expect(section).toHaveTextContent("Outlook Mail");
  expect(screen.getAllByText("Not set up on this Kohda")).toHaveLength(3);
  for (const name of ["Outlook Mail", "Outlook Calendar", "OneDrive"])
    expect(screen.getByRole("switch", { name: `${name} connected` })).toBeDisabled();
});

it("sends a connected GitHub on to its organizations, and says nothing before it's connected", async () => {
  const orgAccess = "https://github.test/orgs";
  let list = [{ ...github, orgAccess }];
  server.use(http.get(api("/workspaces/wsp_1/connections"), () => HttpResponse.json(list)));
  const first = renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  expect(await screen.findByText("GitHub")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Choose organizations on GitHub" })).toBeNull();
  first.unmount();
  list = [{ ...github, orgAccess, account: "ann" }];
  renderAt("/", [{ path: "/", element: <ConnectionsCard workspace={ws} /> }]);
  const link = await screen.findByRole("link", { name: "Choose organizations on GitHub" });
  expect(link).toHaveAttribute("href", orgAccess);
});
