import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { DownloadButton, FileImage } from "@/features/files/fileContent";
import { api, server } from "@/test/server";

const panel = vi.hoisted(() => ({ on: true }));
vi.mock("@/lib/panel", async (real) => ({
  ...(await real<typeof import("@/lib/panel")>()),
  inPanel: () => panel.on,
  panelAuth: () => (panel.on ? { Authorization: "Bearer panel-session" } : {}),
}));

const content = api("/uploads/:id/content");
const file = { id: "up:1", name: "cat.png" };

/** Kohda's answer to someone without a cookie: only the panel's own session opens the file. */
const guarded = http.get(content, ({ request }) =>
  request.headers.get("authorization") === "Bearer panel-session"
    ? new HttpResponse("picture", { headers: { "Content-Type": "image/png" } })
    : new HttpResponse(null, { status: 401 }),
);

beforeEach(() => {
  panel.on = true;
  URL.createObjectURL = vi.fn(() => "blob:copy");
  URL.revokeObjectURL = vi.fn();
});

it("shows a picture in an app's chat panel, with the panel's session", async () => {
  server.use(guarded);
  render(<FileImage workspaceId="w1" fileId="up:1" alt="cat.png" />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading the picture");
  expect(await screen.findByRole("img", { name: "cat.png" })).toHaveAttribute("src", "blob:copy");
});

it("says so when a picture can't be loaded", async () => {
  server.use(http.get(content, () => new HttpResponse(null, { status: 404 })));
  render(<FileImage workspaceId="w1" fileId="up:1" alt="cat.png" />);
  expect(await screen.findByText("Couldn't load this picture.")).toBeInTheDocument();
});

it("saves a file from the panel without leaving the chat", async () => {
  server.use(guarded);
  const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    expect(this.download).toBe("cat.png");
    expect(this.href).toBe("blob:copy");
  });
  render(
    <DownloadButton workspaceId="w1" file={file}>
      Download
    </DownloadButton>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Download" }));
  await vi.waitFor(() => expect(clicked).toHaveBeenCalledOnce());
  clicked.mockRestore();
});

it("in Kohda itself, the browser loads files by their address", () => {
  panel.on = false;
  render(<FileImage workspaceId="w1" fileId="up:1" alt="cat.png" />);
  expect(screen.getByRole("img").getAttribute("src")).toContain("/uploads/up%3A1/content?workspace=w1");
});
