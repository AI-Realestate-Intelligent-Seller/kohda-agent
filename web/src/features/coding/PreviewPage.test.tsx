import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";

import { PreviewPage } from "@/features/coding/PreviewPage";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const show = () => renderAt("/preview/tok", [{ path: "/preview/:token", element: <PreviewPage /> }]);

it("shows the pages without scripts, and moves between them", async () => {
  server.use(
    http.get(api("/preview/tok"), () =>
      HttpResponse.json({
        name: "Shop",
        title: "Add the chat",
        expiresAt: new Date(Date.now() + 3_600_000).toISOString(),
        pages: [
          { file: "page-0.html", path: "/", title: "Home", chat: null },
          { file: "page-1.html", path: "/about", title: "About", chat: { kind: "panel", id: "pnl_1" } },
        ],
        chatPass: null,
      }),
    ),
    http.get(api("/preview/tok/:file"), ({ params }) =>
      HttpResponse.text(`<html><head></head><body>${String(params.file)}</body></html>`),
    ),
  );
  show();
  const home = await screen.findByTitle("Home");
  expect(home).toHaveAttribute("sandbox", "allow-same-origin");
  expect(home.getAttribute("srcdoc")).toMatch(/<head><base href="http[^"]+\/preview\/tok\/">.*page-0\.html/);
  expect(screen.getByText(/ends in 60 min/)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Page"), "/about");
  expect((await screen.findByTitle("About")).getAttribute("srcdoc")).toContain("page-1.html");
  await userEvent.click(screen.getByRole("button", { name: "About the chat button" }));
  expect(screen.getByRole("status")).toHaveTextContent("The chat button goes here");
});

it("says when it has ended", async () => {
  server.use(
    http.get(api("/preview/tok"), () =>
      HttpResponse.json(
        { error: { code: "preview_over", message: "This preview has ended." } },
        { status: 404 },
      ),
    ),
  );
  show();
  expect(await screen.findByRole("alert")).toHaveTextContent("This preview has ended.");
});
