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
};

it("connects, says why when it can't, and never shows the password again", async () => {
  let now: ProjectDatabase = { database: null, changes: [] };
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
      now = { database: shop, changes: [] };
      return HttpResponse.json({ ...now, tables: 4 });
    }),
    http.patch(path, async ({ request }) => {
      now = { database: { ...shop, ...((await request.json()) as object) }, changes: [] };
      return HttpResponse.json(now);
    }),
  );
  renderAt("/", [{ path: "/", element: <DatabaseCard workspaceId="w1" projectId="p1" /> }]);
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
