import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";

import { VisitorsCard } from "@/features/visitors/VisitorsCard";
import type { VisitorSite } from "@/features/visitors/visitorsApi";
import { VisitPage } from "@/features/visitors/VisitPage";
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
      { path: "/", element: <VisitorsCard workspaceId="w1" projectId="p1" canManage={canManage} /> },
    ]);
  const user = userEvent.setup();
  const view = show(true);
  await user.click(screen.getByRole("button", { name: /Public website/ }));
  expect(await screen.findByText("Call me")).toBeInTheDocument();
  expect(screen.getByText(/HTTP 500/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Yes, allow it" }));
  await waitFor(() =>
    expect(saved[0]).toMatchObject({ enabled: true, origins: [SITE, "https://www.shop.test"] }),
  );
  await waitFor(() => expect(screen.queryByRole("button", { name: "Yes, allow it" })).toBeNull());
  view.unmount();

  show(false);
  await user.click(screen.getByRole("button", { name: /Public website/ }));
  expect(await screen.findByLabelText(/Website address/)).toBeDisabled();
  expect(screen.queryByRole("button", { name: /Add (it again|to the public)/ })).toBeNull();
});
