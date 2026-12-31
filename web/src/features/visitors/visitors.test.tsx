import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";

import { appPage } from "@/features/chat/links";
import { WebsiteCard } from "@/features/visitors/WebsiteCard";
import type { VisitorSite } from "@/features/visitors/visitorsApi";
import { VisitPage } from "@/features/visitors/VisitPage";
import * as panel from "@/lib/panel";
import { api, server } from "@/test/server";
import { renderAt } from "@/test/render";

const SITE = "https://shop.test";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

/** The website around the iframe: it answers "ready" the way kohda-panel.js does. */
function website() {
  const parent = {
    postMessage: (msg: { type: string }) => {
      if (msg.type !== "kohda:ready") return;
      const hello = new MessageEvent("message", { data: { type: "kohda:hello" }, origin: SITE });
      Object.defineProperty(hello, "source", { value: parent });
      setTimeout(() => window.dispatchEvent(hello));
    },
  };
  vi.spyOn(window, "parent", "get").mockReturnValue(parent as unknown as Window);
  vi.spyOn(window, "top", "get").mockReturnValue(parent as unknown as Window);
}

const visit = () => renderAt("/visit/vis_1", [{ path: "/visit/:publicId", element: <VisitPage /> }]);
const opened = {
  name: "Shop",
  colours: null,
  contactUrl: `${SITE}/contact`,
  home: SITE,
  welcome: {
    text: "Hi! We clean air.",
    topics: [{ label: "Show me around", ask: "Show me around the shop" }],
  },
  chat: null,
  messages: [],
  draft: null,
  sent: false,
};

it("answers a visitor and sends their message only when they press Send", async () => {
  website();
  const asked: Record<string, string>[] = [];
  const sent: Record<string, string>[] = [];
  const messages = [
    { role: "visitor", text: "A quote please" },
    { role: "kohda", text: "Check this, then press Send." },
  ];
  server.use(
    http.post(api("/visit/vis_1/open"), () => HttpResponse.json(opened)),
    http.post(api("/visit/vis_1/ask"), async ({ request }) => {
      asked.push((await request.json()) as Record<string, string>);
      const draft = { name: "Dana", email: "", message: "A quote please" };
      return HttpResponse.json({ chat: "vch_1", messages, draft, sent: false });
    }),
    http.post(api("/visit/vis_1/send"), async ({ request }) => {
      sent.push((await request.json()) as Record<string, string>);
      return HttpResponse.json({ chat: "vch_1", messages, draft: null, sent: true });
    }),
  );
  visit();
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Your question"), "A quote please{Enter}");
  await user.type(await screen.findByLabelText("Email"), "dana@fox.test");
  expect(asked[0]).toMatchObject({ origin: SITE, text: "A quote please" });
  expect(asked[0]?.visitor).toMatch(/^[\w-]{16,64}$/);
  expect(sent).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Send message" }));
  expect(await screen.findByText(/The team will get back to you/)).toBeInTheDocument();
  expect(sent[0]).toMatchObject({
    chat: "vch_1",
    name: "Dana",
    email: "dana@fox.test",
    message: "A quote please",
  });
});

it("shows the contact page at the limit and keeps what was typed", async () => {
  website();
  server.use(
    http.post(api("/visit/vis_1/open"), () => HttpResponse.json(opened)),
    http.post(api("/visit/vis_1/ask"), () =>
      HttpResponse.json(
        { error: { code: "visitor_limit", message: "That's all for today." } },
        { status: 429 },
      ),
    ),
  );
  visit();
  await userEvent.type(await screen.findByLabelText("Your question"), "One more{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("That's all for today.");
  expect(screen.getByRole("link", { name: "Contact page" })).toHaveAttribute("href", `${SITE}/contact`);
  expect(screen.getByLabelText("Your question")).toHaveValue("One more");
});

const site: VisitorSite = {
  enabled: false,
  publicId: "vis_1",
  origins: [],
  waitingOrigins: [],
  notes: "",
  contactUrl: "",
  perVisitor: 15,
  perDay: 300,
  inquiryUrl: "",
  usedToday: 0,
  pages: [],
  pagesAt: null,
  pagesError: "",
  fromCode: false,
  name: "Shop",
  tryPass: "vis_1.99.x",
  scriptTag: "<script>",
  install: null,
  messages: [],
};

it("lets an owner add it, allow an address and read messages; a member only looks", async () => {
  const url = "*/workspaces/w1/projects/p1/visitors";
  const saved: Record<string, unknown>[] = [];
  let now: VisitorSite = {
    ...site,
    enabled: true,
    origins: [SITE],
    waitingOrigins: ["https://www.shop.test"],
    inquiryUrl: "https://api.shop.test/x",
    messages: [
      {
        id: "m1",
        name: "Dana",
        email: "dana@fox.test",
        message: "Call me",
        delivered: false,
        error: "HTTP 500",
        createdAt: null,
      },
    ],
  };
  server.use(
    http.get(url, () => HttpResponse.json(now)),
    http.put(url, async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      saved.push(body);
      now = { ...now, origins: body.origins as string[], waitingOrigins: [] };
      return HttpResponse.json(now);
    }),
  );
  const show = (canManage: boolean) =>
    renderAt("/", [
      { path: "/", element: <WebsiteCard workspaceId="w1" projectId="p1" canManage={canManage} /> },
    ]);
  const user = userEvent.setup();
  const view = show(true);
  expect(await screen.findByText("Call me")).toBeInTheDocument();
  expect(screen.getByText(/HTTP 500/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Yes, allow it" }));
  await waitFor(() =>
    expect(saved[0]).toMatchObject({ enabled: true, origins: [SITE, "https://www.shop.test"] }),
  );
  await waitFor(() => expect(screen.queryByRole("button", { name: "Yes, allow it" })).toBeNull());
  view.unmount();

  show(false);
  expect(await screen.findByText(/Kohda is reading your website/)).toBeInTheDocument();
  expect(screen.queryByLabelText(/Website address/)).toBeNull();
  expect(screen.queryByRole("button", { name: /Add/ })).toBeNull();
});

it("shows what Kohda learned, the chat to try, and one button to add it", async () => {
  const url = "*/workspaces/w1/projects/p1/visitors";
  let now: VisitorSite = { ...site, fromCode: true, pages: [{ url: "/about", title: "About" }] };
  const saved: Record<string, unknown>[] = [];
  let installs = 0;
  server.use(
    http.get(url, () => HttpResponse.json(now)),
    http.put(url, async ({ request }) => {
      saved.push((await request.json()) as Record<string, unknown>);
      now = { ...now, perVisitor: 5 };
      return HttpResponse.json(now);
    }),
    http.post(`${url}/install`, () => {
      installs++;
      return HttpResponse.json(now, { status: 201 });
    }),
  );
  renderAt("/", [{ path: "/", element: <WebsiteCard workspaceId="w1" projectId="p1" canManage /> }]);
  const user = userEvent.setup();
  expect(await screen.findByText(/Kohda read 1 page of Shop from its code/)).toBeInTheDocument();
  expect(screen.getByTitle("Try the chat")).toHaveAttribute("src", "/visit/vis_1?pass=vis_1.99.x&bare=1");
  const limit = screen.getByLabelText("Questions each visitor can ask a day");
  await user.clear(limit);
  await user.type(limit, "5{Enter}");
  await waitFor(() => expect(saved[0]).toMatchObject({ perVisitor: 5, perDay: 300, enabled: false }));
  await user.click(screen.getByRole("button", { name: "Add to my website" }));
  await waitFor(() => expect(installs).toBe(1));
});

it("opens with a pass on Kohda's own pages, without the website's word", async () => {
  vi.spyOn(window, "top", "get").mockReturnValue({} as Window);
  const bodies: Record<string, string>[] = [];
  server.use(
    http.post(api("/visit/vis_1/open"), async ({ request }) => {
      bodies.push((await request.json()) as Record<string, string>);
      return HttpResponse.json(opened);
    }),
  );
  renderAt("/visit/vis_1?pass=p1&bare=1", [{ path: "/visit/:publicId", element: <VisitPage /> }]);
  expect(await screen.findByLabelText("Your question")).toBeInTheDocument();
  expect(bodies[0]).toMatchObject({ pass: "p1", origin: window.location.origin });
});

it("sends attached files with the question and talks when asked to", async () => {
  website();
  const asked: { text: string; files?: { name: string; type: string; data: string }[] }[] = [];
  let fail = true;
  server.use(
    http.post(api("/visit/vis_1/open"), () =>
      HttpResponse.json({ ...opened, voice: { transcribe: true, speak: true } }),
    ),
    http.post(api("/visit/vis_1/ask"), async ({ request }) => {
      asked.push((await request.json()) as (typeof asked)[number]);
      if (fail) return HttpResponse.json({ error: { code: "x", message: "Try again." } }, { status: 503 });
      const messages = [
        { role: "visitor", text: "Please take a look at the attached files.", files: ["plan.txt"] },
        { role: "kohda", text: "It fits." },
      ];
      return HttpResponse.json({ chat: "vch_1", messages, draft: null, sent: false });
    }),
  );
  visit();
  const user = userEvent.setup();
  expect(await screen.findByLabelText("Attach files")).toBeInTheDocument();
  await user.upload(screen.getByLabelText("Files"), new File(["hello"], "plan.txt", { type: "text/plain" }));
  expect(await screen.findByText("plan.txt")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
  expect(screen.getByLabelText("Remove plan.txt")).toBeInTheDocument(); // kept for another try
  fail = false;
  await user.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("It fits.")).toBeInTheDocument();
  expect(asked[1]).toMatchObject({ files: [{ name: "plan.txt", type: "text/plain", data: btoa("hello") }] });
  expect(screen.queryByLabelText("Remove plan.txt")).toBeNull();
});

it("greets, offers things to ask, and opens the website's own links in place", async () => {
  website();
  const asked: Record<string, string>[] = [];
  server.use(
    http.post(api("/visit/vis_1/open"), () => HttpResponse.json(opened)),
    http.post(api("/visit/vis_1/ask"), async ({ request }) => {
      asked.push((await request.json()) as Record<string, string>);
      const messages = [
        { role: "visitor", text: "Show me around the shop" },
        { role: "kohda", text: `Start with [Delivery](${SITE}/delivery) or [Prices](/prices).` },
      ];
      return HttpResponse.json({ chat: "vch_1", messages, draft: null, sent: false });
    }),
  );
  visit();
  expect(await screen.findByText("Hi! We clean air.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Show me around" }));
  const link = await screen.findByRole("link", { name: "Delivery" });
  expect(asked[0]).toMatchObject({ text: "Show me around the shop" });
  expect(screen.queryByRole("button", { name: "Show me around" })).not.toBeInTheDocument();
  // both open in the website itself, not in a new tab
  expect(fireEvent.click(link)).toBe(false);
  expect(fireEvent.click(screen.getByRole("link", { name: "Prices" }))).toBe(false);
  expect(screen.getByRole("link", { name: "Prices" })).toHaveAttribute("href", `${SITE}/prices`);
  expect(appPage("https://elsewhere.test/")).toBeNull();
});

it("says the greeting aloud when it opens for someone new, or at their first click", async () => {
  website();
  vi.stubGlobal(
    "URL",
    Object.assign(URL, { createObjectURL: () => "blob:hello", revokeObjectURL: () => {} }),
  );
  let hellos = 0;
  let allowed = false;
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(async () => {
    if (!allowed) throw new DOMException("click first", "NotAllowedError");
  });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.spyOn(panel, "welcomeSeen").mockReturnValue(true);
  server.use(
    http.post(api("/visit/vis_1/open"), () =>
      HttpResponse.json({ ...opened, voice: { transcribe: true, speak: true } }),
    ),
    http.post(api("/visit/vis_1/hello"), () => {
      hellos++;
      return new HttpResponse(new Uint8Array([1]), { headers: { "Content-Type": "audio/mpeg" } });
    }),
  );
  visit();
  await waitFor(() => expect(play).toHaveBeenCalledTimes(1)); // the browser says no
  expect(await screen.findByRole("button", { name: "Hear it" })).toBeInTheDocument();
  allowed = true;
  await userEvent.click(screen.getByText("Hi! We clean air."));
  expect(await screen.findByRole("button", { name: "Stop" })).toBeInTheDocument();
  await waitFor(() => expect(play).toHaveBeenCalledTimes(2));
  expect(hellos).toBe(1);
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(screen.getByRole("button", { name: "Hear it" })).toBeInTheDocument();
  await userEvent.click(screen.getByText("Hi! We clean air."));
  expect(play).toHaveBeenCalledTimes(2); // once by itself
});
