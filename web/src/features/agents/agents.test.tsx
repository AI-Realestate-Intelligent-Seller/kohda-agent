import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { AgentPicker } from "@/features/agents/AgentPicker";
import type { Agent } from "@/features/agents/agentsApi";
import { AgentsPage } from "@/features/agents/AgentsPage";
import { ConfirmCard } from "@/features/chat/ConfirmCard";
import { HomePage } from "@/features/home/HomePage";
import { ReadAloudProvider } from "@/features/voice/ReadAloudProvider";
import { useWorkspace } from "@/features/workspaces/useWorkspace";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

vi.mock("@/lib/panel", async (real) => ({ ...(await real<object>()), inPanel: () => inApp }));
let inApp = false;
afterEach(() => {
  inApp = false;
});

const agent = (over: Partial<Agent> = {}): Agent => ({
  id: "agt_1",
  name: "Writer",
  useFor: "Captions",
  instructions: "Write captions.",
  tools: ["web"],
  shared: false,
  mine: true,
  creator: "Ann Lee",
  version: 2,
  updatedAt: "2026-12-28T10:00:00Z",
  canEdit: true,
  canShare: true,
  ...over,
});

const list = (agents: Agent[], canManage = true) =>
  http.get(api("/workspaces/wsp_1/agents"), () =>
    HttpResponse.json({
      agents,
      canManage,
      tools: [
        { id: "web", label: "Web" },
        { id: "gmail", label: "Gmail" },
      ],
      ready: [{ key: "researcher", name: "Researcher", useFor: "Topics", instructions: "x", tools: [] }],
    }),
  );

const me = http.get(api("/auth/me"), () =>
  HttpResponse.json({
    user: { id: "usr_1", email: "ann@example.test", name: "Ann Lee", avatarUrl: null },
    workspaces: [{ id: "wsp_1", name: "Team", role: "owner", createdAt: "2026-12-01T00:00:00Z" }],
  }),
);

function InWorkspace({ children }: { children: React.ReactNode }) {
  return useWorkspace() ? <>{children}</> : null;
}

function Address() {
  return <output>{useLocation().search}</output>;
}

const page = {
  path: "/w/:workspaceId/agents",
  element: (
    <InWorkspace>
      <ReadAloudProvider workspaceId="wsp_1">
        <AgentsPage />
      </ReadAloudProvider>
    </InWorkspace>
  ),
};

describe("AgentsPage", () => {
  it("lists agents, starts a chat with one, and saves an edit from its version", async () => {
    const saved: unknown[] = [];
    server.use(
      me,
      list([
        agent(),
        agent({ id: "agt_2", name: "Helper", shared: true, mine: false, canEdit: false, canShare: false }),
      ]),
      http.put(api("/workspaces/wsp_1/agents/agt_1"), async ({ request }) => {
        saved.push(await request.json());
        return HttpResponse.json(agent({ version: 3 }));
      }),
    );
    renderAt("/w/wsp_1/agents", [page]);
    const mine = await screen.findByRole("region", { name: "Mine" });
    expect(within(mine).getByRole("link", { name: "Use in a new chat" })).toHaveAttribute(
      "href",
      "/w/wsp_1/chat?agent=agt_1",
    );
    expect(screen.queryByRole("button", { name: "Manage Helper" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Manage Writer" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Edit" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Gmail" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toMatchObject({ name: "Writer", tools: ["web", "gmail"], version: 2 });
  });
});

describe("AgentPicker", () => {
  it("puts the agent in the new chat's address, in place of a project", async () => {
    server.use(list([agent()]));
    renderAt("/chat?project=prj_1", [
      {
        path: "/chat",
        element: (
          <>
            <AgentPicker workspaceId="wsp_1" disabled={false} />
            <Address />
          </>
        ),
      },
    ]);
    await userEvent.click(await screen.findByRole("button", { name: "Chat agent: No agent" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Writer/ }));
    expect(screen.getByRole("status")).toHaveTextContent(/^\?agent=agt_1$/);
  });

  it("starts a chat from home with the agent picked there", async () => {
    const asked: unknown[] = [];
    server.use(
      me,
      list([agent()]),
      http.get(api("/status"), () => HttpResponse.json({ enabled: true })),
      http.get(api("/workspaces/wsp_1/projects"), () => HttpResponse.json([])),
      http.post(api("/ask"), async ({ request }) => {
        asked.push(await request.json());
        return HttpResponse.json(
          { error: { code: "limit", message: "That's all for today." } },
          { status: 429 },
        );
      }),
    );
    renderAt("/w/wsp_1", [
      {
        path: "/w/:workspaceId",
        element: (
          <InWorkspace>
            <TooltipProvider>
              <ReadAloudProvider workspaceId="wsp_1">
                <HomePage />
              </ReadAloudProvider>
            </TooltipProvider>
          </InWorkspace>
        ),
      },
      { path: "/w/:workspaceId/chat", element: <Address /> },
    ]);
    await userEvent.click(await screen.findByRole("button", { name: "Chat agent: No agent" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Writer/ }));
    expect(await screen.findByRole("button", { name: "Chat agent: Writer" })).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox"), "Write a caption{Enter}");
    expect(await screen.findByRole("status")).toHaveTextContent(/^\?agent=agt_1$/);
    await waitFor(() => expect(asked).toHaveLength(1));
    expect(asked[0]).toMatchObject({ text: "Write a caption", agentId: "agt_1" });
  });
});

describe("in an app's chat panel", () => {
  const picker = (chat?: { agent: { id: string; name: string } | null }) => {
    inApp = true;
    renderAt("/w/wsp_1/chat/t1", [
      {
        path: "/w/wsp_1/chat/t1",
        element: <AgentPicker workspaceId="wsp_1" disabled={false} small chat={chat} />,
      },
      { path: "/w/wsp_1/chat", element: <Address /> },
    ]);
  };

  it("lets a user pick an agent, in a new chat, and nothing else", async () => {
    server.use(list([agent({ shared: true, canEdit: false, canShare: false })], false));
    picker({ agent: null });
    await userEvent.click(await screen.findByRole("button", { name: "Chat agent: No agent" }));
    expect(screen.queryByRole("menuitem", { name: /Manage/ })).toBeNull();
    await userEvent.click(await screen.findByRole("menuitem", { name: /Writer/ }));
    expect(await screen.findByRole("status")).toHaveTextContent(/^\?agent=agt_1$/);
  });

  it("shows no picker to a user when there are no agents, and an admin where to make one", async () => {
    server.use(list([], false));
    picker();
    await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
    server.use(list([], true));
    picker();
    await userEvent.click(await screen.findByRole("button", { name: "Chat agent: No agent" }));
    expect(await screen.findByRole("menuitem", { name: "Manage AI agents" })).toBeInTheDocument();
  });

  it("lets an admin turn an agent off for everyone", async () => {
    inApp = true;
    const sent: unknown[] = [];
    server.use(
      me,
      list([agent({ shared: true })]),
      http.put(api("/workspaces/wsp_1/agents/agt_1/shared"), async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(agent());
      }),
    );
    renderAt("/w/wsp_1/agents", [page]);
    await screen.findByRole("region", { name: "On for everyone" });
    await userEvent.click(screen.getByRole("button", { name: "Manage Writer" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Turn off for everyone" }));
    await waitFor(() => expect(sent).toEqual([{ shared: false }]));
  });
});

describe("ConfirmCard", () => {
  it("folds a long field but keeps all of it", () => {
    const text = `${"Be brief. ".repeat(300)}The end.`;
    renderAt("/", [
      {
        path: "/",
        element: (
          <ConfirmCard
            changes={[
              { id: "a", label: "Create agent", summary: "Make it.", fields: [["Instructions", text]] },
            ]}
            busy={false}
            onConfirm={() => {}}
            onCancel={() => {}}
          />
        ),
      },
    ]);
    expect(screen.getByText("Show all")).toBeInTheDocument();
    expect(screen.getByText(/The end\.$/)).toBeInTheDocument();
  });
});
