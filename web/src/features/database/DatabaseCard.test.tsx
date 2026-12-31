import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { DatabaseCard } from "@/features/database/DatabaseCard";
import type { ProjectDatabase } from "@/features/database/databaseApi";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const path = api("/workspaces/w1/projects/p1/database");
const shop = {
  host: "db.example.com",
  port: 5432,
  name: "shop",
  user: "kohda",
  allowChanges: true,
  updatedAt: "2026-12-28T10:00:00Z",
  engine: "PostgreSQL",
  viaApp: false,
};

it("connects, says why when it can't, and never shows the password again", async () => {
  let now: ProjectDatabase = { database: null, changes: [], auto: null, canAuto: false, services: [] };
  const sent: unknown[] = [];
  server.use(
    http.get(path, () => HttpResponse.json(now)),
    http.put(path, async ({ request }) => {
      const body = (await request.json()) as { secret: string };
      sent.push(body);
      if (body.secret.includes("wrong"))
        return HttpResponse.json(
          { error: { code: "cannot_connect", message: "The database refused the user name or password." } },
          { status: 400 },
        );
      now = { database: shop, changes: [], auto: null, canAuto: false, services: [] };
      return HttpResponse.json({ ...now, tables: 4 });
    }),
    http.patch(path, async ({ request }) => {
      now = {
        database: { ...shop, ...((await request.json()) as object) },
        changes: [],
        auto: null,
        canAuto: false,
        services: [],
      };
      return HttpResponse.json(now);
    }),
  );
  renderAt("/", [{ path: "/", element: <DatabaseCard workspaceId="w1" projectId="p1" /> }]);
  await userEvent.click(await screen.findByRole("button", { name: /^Database/ }));
  const user = userEvent.setup();
  const field = await screen.findByLabelText("Connection string");
  expect(field).toHaveAttribute("type", "password");
  await user.click(field);
  await user.paste("postgresql://kohda:wrong@db.example.com/shop");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("refused the user name or password");

  await user.clear(field);
  await user.click(field);
  await user.paste("postgresql://kohda:right@db.example.com/shop");
  await user.click(screen.getByRole("button", { name: "Connect" }));
  expect(await screen.findByText("kohda · db.example.com:5432")).toBeInTheDocument();
  expect(screen.queryByLabelText("Connection string")).not.toBeInTheDocument();
  expect(sent[1]).toEqual({ secret: "postgresql://kohda:right@db.example.com/shop", allowChanges: true });

  const changes = screen.getByRole("switch", { name: "Kohda may change data, after Confirm" });
  await user.click(changes);
  await vi.waitFor(() => expect(changes).not.toBeChecked());
});

it("connects through the app with nothing to paste", async () => {
  const none = { database: null, changes: [], canAuto: true, services: [] };
  let now: ProjectDatabase = { ...none, auto: null };
  const sent: unknown[] = [];
  server.use(
    http.get(path, () => HttpResponse.json(now)),
    http.post(`${path}/auto`, async ({ request }) => {
      const body = (await request.json()) as { address: string };
      sent.push(body);
      now = body.address
        ? {
            ...none,
            auto: null,
            database: { ...shop, engine: "MySQL", viaApp: true, host: "shop.example.com" },
          }
        : { ...none, auto: { state: "building", error: "", task: { id: "t1", number: 4, status: "ready" } } };
      return HttpResponse.json(now);
    }),
  );
  const view = renderAt("/", [{ path: "/", element: <DatabaseCard workspaceId="w1" projectId="p1" /> }]);
  await userEvent.click(await screen.findByRole("button", { name: /^Database/ }));
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Connect automatically" }));
  expect(await screen.findByRole("status")).toHaveTextContent("task #4, ready for you to check and approve");
  view.unmount();

  now = { ...none, auto: { state: "waiting", error: "shop.example.com didn't answer.", task: null } };
  renderAt("/", [{ path: "/", element: <DatabaseCard workspaceId="w1" projectId="p1" /> }]);
  await userEvent.click(await screen.findByRole("button", { name: /^Database/ }));
  expect(await screen.findByText(/The last try: shop.example.com didn't answer/)).toBeInTheDocument();
  await user.click(screen.getByLabelText(/web address/));
  await user.paste("shop.example.com");
  await user.click(screen.getByRole("button", { name: "Try now" }));
  expect(await screen.findByText("MySQL · through shop.example.com")).toBeInTheDocument();
  expect(sent).toEqual([{ address: "" }, { address: "shop.example.com" }]);
});

it("connects Firebase by signing in, and asks which project", async () => {
  const none = {
    changes: [],
    auto: null,
    canAuto: true,
    services: [{ name: "firebase" as const, available: true, used: true }],
  };
  let now: ProjectDatabase = { ...none, database: null };
  const sent: unknown[] = [];
  server.use(
    http.get(path, () => HttpResponse.json(now)),
    http.post(`${path}/hosted`, async ({ request }) => {
      const body = (await request.json()) as { project: string };
      sent.push(body);
      if (!body.project)
        return HttpResponse.json({
          choices: [
            { id: "shop-1", name: "Shop" },
            { id: "blog-1", name: "Blog" },
          ],
        });
      now = { ...none, database: { ...shop, engine: "Firestore", name: "Shop" } };
      return HttpResponse.json({ ...now, tables: 1 });
    }),
  );
  // back from signing in there: it carries on by itself
  renderAt("/?database=firebase", [{ path: "/", element: <DatabaseCard workspaceId="w1" projectId="p1" /> }]);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Shop" }));
  await vi.waitFor(() => expect(screen.queryByText("Which project is this app's?")).not.toBeInTheDocument());
  expect(sent).toEqual([
    { service: "firebase", project: "" },
    { service: "firebase", project: "shop-1" },
  ]);
});
