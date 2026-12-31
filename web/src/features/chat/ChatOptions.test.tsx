import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import type { ThreadSummary } from "@/api/types";
import { UserBubble } from "@/features/chat/MessageView";
import { SharedPage } from "@/features/chat/SharedPage";
import { ThreadList } from "@/features/chat/ThreadList";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

vi.mock("@/features/workspaces/useWorkspace", () => ({
  useCurrentWorkspace: () => ({ id: "ws1", name: "Team", role: "owner" }),
}));

const chat = (id: string, more: Partial<ThreadSummary> = {}): ThreadSummary => ({
  id,
  title: `Chat ${id}`,
  updatedAt: "2026-12-31T10:00:00Z",
  bookmarked: false,
  archived: false,
  ...more,
});

describe("the sidebar's chats", () => {
  let chats: ThreadSummary[];
  beforeEach(() => {
    chats = [chat("a"), chat("b")];
    server.use(
      http.get(api("/threads"), ({ request }) => {
        const archived = new URL(request.url).searchParams.get("archived") === "true";
        return HttpResponse.json(chats.filter((c) => !!c.archived === archived));
      }),
      http.get(api("/threads/bookmarks"), () =>
        HttpResponse.json([{ threadId: "b", id: "q1", text: "The plan", title: "Chat b" }]),
      ),
      http.patch(api("/threads/:id"), async ({ params, request }) => {
        const found = chats.find((c) => c.id === params.id)!;
        Object.assign(found, await request.json());
        return HttpResponse.json(found);
      }),
      http.delete(api("/threads/:id"), ({ params }) => {
        chats = chats.filter((c) => c.id !== params.id);
        return HttpResponse.json({ deleted: true });
      }),
    );
    renderAt("/w/ws1/chat", [{ path: "/w/:workspaceId/chat", element: <ThreadList /> }]);
  });
  const choose = async (title: string, option: string) => {
    await userEvent.click(await screen.findByRole("button", { name: `Options for ${title}` }));
    await userEvent.click(await screen.findByRole("menuitem", { name: option }));
  };

  it("moves a bookmarked chat under its own title", async () => {
    await choose("Chat a", "Bookmark chat");
    const marked = await screen.findByRole("navigation", { name: "Bookmarked chats" });
    expect(within(marked).getByText("Chat a")).toBeInTheDocument();
    expect(
      within(screen.getByRole("navigation", { name: "Recent chats" })).queryByText("Chat a"),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "The plan" })).toHaveAttribute("href", "/w/ws1/chat/b#q1");
  });

  it("puts an archived chat away, and finds it again", async () => {
    await choose("Chat a", "Archive chat");
    await waitFor(() => expect(screen.queryByText("Chat a")).not.toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "Archived chats" }));
    expect(await screen.findByText("Chat a")).toBeInTheDocument();
    await choose("Chat a", "Unarchive chat");
    const recent = screen.getByRole("navigation", { name: "Recent chats" });
    expect(await within(recent).findByText("Chat a")).toBeInTheDocument();
  });

  it("asks before deleting", async () => {
    await choose("Chat a", "Delete chat");
    expect(chats).toHaveLength(2);
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(chats.map((c) => c.id)).toEqual(["b"]));
  });
});

describe("a sent message", () => {
  it("can be changed and sent again, or left alone", async () => {
    const onEdit = vi.fn();
    renderAt("/", [
      {
        path: "/",
        element: <UserBubble text="Helo" workspaceId="ws1" onOpenFile={vi.fn()} onEdit={onEdit} sent />,
      },
    ]);
    await userEvent.click(screen.getByRole("button", { name: "Edit message" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.getByText("Helo")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit message" }));
    const box = screen.getByRole("textbox", { name: "Edit your message" });
    await userEvent.clear(box);
    await userEvent.type(box, "Hello{Enter}");
    expect(onEdit).toHaveBeenCalledExactlyOnceWith("Hello");
  });
});

describe("a shared chat's page", () => {
  const open = () => renderAt("/share/s1", [{ path: "/share/:shareId", element: <SharedPage /> }]);

  it("shows the copy", async () => {
    server.use(
      http.get(api("/shared/s1"), () =>
        HttpResponse.json({
          title: "Plans",
          sharedAt: "2026-12-31T10:00:00Z",
          messages: [
            { role: "user", text: "The plan?", files: [{ name: "a.pdf", mimeType: "application/pdf" }] },
            {
              role: "assistant",
              text: "Here it is.",
              sources: [],
              images: [],
              files: [{ id: "up:1", name: "plan.docx", mimeType: "x/y" }],
            },
          ],
        }),
      ),
    );
    open();
    expect(await screen.findByText("Here it is.")).toBeInTheDocument();
    expect(screen.getByText("a.pdf").closest("a")).toBeNull();
    expect(screen.getByRole("link", { name: "plan.docx" })).toHaveAttribute(
      "href",
      expect.stringContaining("/shared/s1/files/up%3A1/content?download=1"),
    );
  });

  it("offers a sign-in only when that would help", async () => {
    server.use(
      http.get(api("/shared/s1"), () =>
        HttpResponse.json(
          { error: { code: "unauthorized", message: "Sign in to open this chat." } },
          { status: 401 },
        ),
      ),
    );
    open();
    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/sign-in?next=%2Fshare%2Fs1",
    );
  });
});
