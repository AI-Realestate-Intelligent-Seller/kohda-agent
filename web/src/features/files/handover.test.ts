import { http, HttpResponse } from "msw";

import { attachFile, callWithFiles } from "@/features/files/handover";
import { api, server } from "@/test/server";

const page = vi.hoisted(() => ({
  takes: true,
  call: vi.fn((_call: unknown) => Promise.resolve({ status: 200, body: "{}" })),
  send: vi.fn((_file: Blob, name: string) =>
    Promise.resolve({ id: `up:app-${name.replace(/\W/g, "")}00`, name, mimeType: "image/png", size: 3 }),
  ),
}));
vi.mock("@/lib/panel", async (real) => ({
  ...(await real<typeof import("@/lib/panel")>()),
  appTakesFiles: () => page.takes,
  callApp: page.call,
  sendToApp: page.send,
}));

const kohdaHas = (id: string, name: string) =>
  http.get(api("/uploads/:id/content"), ({ params }) =>
    params.id === id
      ? new HttpResponse("abc", {
          headers: {
            "X-File-Type": "image/png",
            "Content-Disposition": `attachment; filename*=UTF-8''${name}`,
          },
        })
      : HttpResponse.json({ error: { code: "not_found", message: "No such file." } }, { status: 404 }),
  );

beforeEach(() => {
  page.takes = true;
  page.call.mockClear();
  page.send.mockClear();
});

it("puts Kohda's files in the app before a change, once, and leaves the app's own ids", async () => {
  server.use(kohdaHas("up:kohda-file-1", "my%20face.png"));
  const body = {
    photo: "up:kohda-file-1",
    clips: [{ file: "up:hub-clip-0001" }],
    note: "up:kohda-file-1 is me",
  };
  await callWithFiles("w1", { method: "POST", path: "/x", body });
  await callWithFiles("w1", { method: "POST", path: "/x", body });
  expect(page.send).toHaveBeenCalledTimes(1);
  expect(page.send.mock.calls[0]?.[1]).toBe("my face.png");
  expect(page.call).toHaveBeenLastCalledWith({
    method: "POST",
    path: "/x",
    body: {
      photo: "up:app-myfacepng00",
      clips: [{ file: "up:hub-clip-0001" }],
      note: "up:kohda-file-1 is me",
    },
  });
});

it("doesn't make the change when a file couldn't be sent, and tries the file again next time", async () => {
  server.use(kohdaHas("up:kohda-file-2", "a.png"));
  page.send.mockRejectedValueOnce(new Error("The storage is full."));
  const call = { method: "POST", path: "/x", body: { photo: "up:kohda-file-2" } };
  const failed = await callWithFiles("w1", call);
  expect(failed.status).toBe(0);
  expect(failed.error).toContain("The storage is full.");
  expect(page.call).not.toHaveBeenCalled();
  expect((await callWithFiles("w1", call)).status).toBe(200);
});

it("sends videos and files Kohda can't read straight to the app", async () => {
  server.use(
    http.post(api("/uploads"), () =>
      HttpResponse.json({ error: { code: "unsupported", message: "No." } }, { status: 415 }),
    ),
  );
  const add = (name: string, type: string) =>
    attachFile("w1", new File(["abc"], name, { type }), () => undefined);
  expect((await add("clip.mp4", "video/mp4")).id).toBe("up:app-clipmp400");
  expect((await add("plan.dwg", "application/acad")).id).toBe("up:app-plandwg00");
  page.takes = false;
  await expect(add("plan.dwg", "application/acad")).rejects.toThrow("No.");
});
