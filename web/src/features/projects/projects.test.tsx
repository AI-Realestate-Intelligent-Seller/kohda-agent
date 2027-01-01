import { ReadAloudProvider } from "@/features/voice/ReadAloudProvider";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { HomePage } from "@/features/home/HomePage";
import type { Role } from "@/api/types";
import { BranchPicker } from "@/features/projects/BranchPicker";
import { formatCost, formatDuration, parseRepoLink } from "@/features/projects/format";
import { LinkedRepos } from "@/features/projects/LinkedRepos";
import { OnboardDialog } from "@/features/projects/OnboardDialog";
import { ProjectsPage } from "@/features/projects/ProjectsPage";
import { ReviewPanel } from "@/features/projects/ReviewPanel";
import { RunProgress } from "@/features/projects/RunProgress";
import type { Project, ProfileReview, Run } from "@/features/projects/types";
import { useWorkspace } from "@/features/workspaces/useWorkspace";
import { previewName, readPreview } from "@/lib/preview";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const me = (role: Role) =>
  http.get(api("/auth/me"), () =>
    HttpResponse.json({
      user: { id: "usr_1", email: "ann@example.test", name: "Ann Lee", avatarUrl: null },
      workspaces: [{ id: "wsp_1", name: "Team", role, createdAt: "2026-12-01T00:00:00Z" }],
    }),
  );

const steps = (states: Run["steps"][number]["state"][]): Run["steps"] =>
  (["access", "download", "map", "read", "profile", "index"] as const).map((name, i) => ({
    name,
    state: states[i] ?? "pending",
    detail: states[i] === "done" ? `${name} done` : states[i] === "running" ? `${name}…` : "",
    startedAt: null,
    finishedAt: null,
  }));

const run = (over: Partial<Run> = {}): Run => ({
  id: "run_1",
  status: "running",
  branch: "main",
  commitSha: "a1b2c3d4e5",
  steps: steps(["done", "done", "running"]),
  stats: {},
  costUsd: 0.384,
  inputTokens: 1000,
  outputTokens: 200,
  modelCalls: 2,
  error: null,
  createdAt: "2026-12-24T10:00:00Z",
  finishedAt: null,
  ...over,
});

const project = (over: Partial<Project> = {}): Project => ({
  id: "prj_1",
  name: "todo",
  repo: "acme/todo",
  private: true,
  branch: "main",
  status: "draft",
  latestProfileId: "prf_1",
  approvedProfileId: null,
  createdAt: "2026-12-24T10:00:00Z",
  updatedAt: "2026-12-24T10:00:00Z",
  latestRun: run({ status: "needs_review", steps: steps(["done", "done", "done", "done", "done", "done"]) }),
  summary: "A to-do app for small teams.",
  domain: "task management",
  promptIdeas: ["Where are tasks created?"],
  ...over,
});

/** Pages read the workspace from /auth/me: render once it's there. */
function InWorkspace({ children }: { children: React.ReactNode }) {
  return useWorkspace() ? <>{children}</> : null;
}

describe("format", () => {
  it("reads GitHub links", () => {
    expect(parseRepoLink("acme/todo")).toEqual({ repo: "acme/todo", branch: null });
    expect(parseRepoLink("https://github.com/acme/todo/tree/feature/x")).toEqual({
      repo: "acme/todo",
      branch: "feature/x",
    });
    expect(parseRepoLink("git@github.com:acme/todo.git")).toEqual({ repo: "acme/todo", branch: null });
    expect(parseRepoLink("https://gitlab.com/acme/todo")).toBeNull();
  });
  it("shows costs", () => {
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.0042)).toBe("$0.0042");
    expect(formatCost(1.234)).toBe("$1.23");
    expect(formatCost(null)).toBe("—");
  });
  it("shows times", () => {
    expect(formatDuration(45)).toBe("45s");
    expect(formatDuration(272)).toBe("4m 32s");
    expect(formatDuration(4320)).toBe("1h 12m");
    expect(formatDuration(null)).toBe("—");
  });
});

describe("RunProgress", () => {
  it("shows each step, the cost, and Cancel while it runs", async () => {
    const cancelled: string[] = [];
    renderAt("/", [
      { path: "/", element: <RunProgress run={run()} canCancel onCancel={() => cancelled.push("x")} /> },
    ]);
    const list = screen.getByRole("list", { name: "Onboarding steps" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(7);
    expect(screen.getByText("download done")).toBeInTheDocument();
    expect(screen.getByText(/Cost so far \$0\.38 · 2 Claude calls · main @ a1b2c3d/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(cancelled).toEqual(["x"]);
  });

  it("shows why a run failed, and no Cancel", () => {
    renderAt("/", [
      {
        path: "/",
        element: (
          <RunProgress
            run={run({
              status: "failed",
              error: "Your GitHub connection can't see acme/todo.",
              steps: steps(["failed"]),
            })}
            canCancel
            onCancel={() => {}}
          />
        ),
      },
    ]);
    expect(screen.getByText("Your GitHub connection can't see acme/todo.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  });
});

it("lets an owner choose or clear a chat project and open onboarding from home", async () => {
  const user = userEvent.setup();
  server.use(
    me("owner"),
    http.get(api("/status"), () => HttpResponse.json({ enabled: true })),
    http.get(api("/workspaces/wsp_1/github/repos"), () => HttpResponse.json([])),
    http.get(api("/workspaces/wsp_1/agents"), () => HttpResponse.json({ agents: [], tools: [], ready: [] })),
    http.get(api("/workspaces/wsp_1/projects"), () =>
      HttpResponse.json([project(), project({ id: "pending", name: "pending", latestProfileId: null })]),
    ),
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
  ]);
  const picker = await screen.findByRole("button", { name: "Chat project: General chat" });
  await user.click(picker);
  expect(await screen.findByRole("menuitem", { name: "Pending" })).toHaveAttribute("aria-disabled", "true");
  expect(screen.queryByText(/acme\/todo/)).not.toBeInTheDocument();
  await user.click(screen.getByRole("menuitem", { name: "Todo" }));
  expect(picker).toHaveTextContent("Todo");
  await user.click(picker);
  await user.click(screen.getByRole("menuitem", { name: "General chat" }));
  expect(picker).toHaveTextContent("General chat");
  await user.click(screen.getByRole("button", { name: "Onboard your agent" }));
  expect(await screen.findByRole("dialog", { name: "Onboard your agent" })).toBeInTheDocument();
});

describe("ProjectsPage", () => {
  it("lists projects and lets owners onboard", async () => {
    server.use(
      me("owner"),
      http.get(api("/workspaces/wsp_1/projects"), () => HttpResponse.json([project()])),
    );
    renderAt("/w/wsp_1/projects", [
      {
        path: "/w/:workspaceId/projects",
        element: (
          <InWorkspace>
            <ProjectsPage />
          </InWorkspace>
        ),
      },
    ]);
    expect(await screen.findByText("Todo")).toBeInTheDocument();
    expect(screen.getByText("Draft – needs review")).toBeInTheDocument();
    expect(screen.getByText("A to-do app for small teams.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Onboard your agent" })).toBeInTheDocument();
  });

  it("members see projects but can't onboard", async () => {
    server.use(
      me("member"),
      http.get(api("/workspaces/wsp_1/projects"), () => HttpResponse.json([])),
    );
    renderAt("/w/wsp_1/projects", [
      {
        path: "/w/:workspaceId/projects",
        element: (
          <InWorkspace>
            <ProjectsPage />
          </InWorkspace>
        ),
      },
    ]);
    expect(await screen.findByText("No projects yet")).toBeInTheDocument();
    expect(
      screen.getByText(/An owner or admin of this workspace can onboard your agent/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Onboard your agent" })).not.toBeInTheDocument();
  });
});

describe("OnboardDialog", () => {
  it("picks a repo and its default branch, then starts", async () => {
    let sent: unknown = null;
    server.use(
      http.get(api("/workspaces/wsp_1/github/repos"), () =>
        HttpResponse.json([
          {
            fullName: "acme/todo",
            private: true,
            defaultBranch: "main",
            description: "The to-do app",
            pushedAt: null,
          },
          { fullName: "acme/site", private: false, defaultBranch: "main", description: "", pushedAt: null },
        ]),
      ),
      http.get(api("/workspaces/wsp_1/github/repos/acme/todo/branches"), () =>
        HttpResponse.json({ defaultBranch: "main", branches: ["main", "dev"] }),
      ),
      http.post(api("/workspaces/wsp_1/projects"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(project({ status: "onboarding" }), { status: 201 });
      }),
    );
    renderAt("/", [
      { path: "/", element: <OnboardDialog workspaceId="wsp_1" open onOpenChange={() => {}} /> },
      { path: "/w/:ws/projects/:id", element: <p>project page</p> },
    ]);
    await userEvent.type(await screen.findByLabelText("Repository"), "todo");
    await userEvent.click(await screen.findByRole("button", { name: /acme\/todo/ }));
    const branch = await screen.findByLabelText("Branch");
    await waitFor(() => expect(branch).toHaveValue("main"));
    expect(within(branch).getByRole("option", { name: "main (default)" })).toBeInTheDocument();
    expect(screen.getByText(/Everyone in this workspace can ask Kohda about this code/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByText("project page")).toBeInTheDocument();
    expect(sent).toEqual({ repo: "acme/todo", branch: "main", openToUsers: false });
  });

  it("adds the app's other repos, and any of them can be the main one", async () => {
    let sent: unknown = null;
    const repo = (fullName: string) => ({
      fullName,
      private: true,
      defaultBranch: "main",
      description: "",
      pushedAt: null,
    });
    server.use(
      http.get(api("/workspaces/wsp_1/github/repos"), () =>
        HttpResponse.json([repo("acme/crm"), repo("acme/backend")]),
      ),
      http.get(api("/workspaces/wsp_1/github/repos/acme/:name/branches"), () =>
        HttpResponse.json({ defaultBranch: "main", branches: ["main"] }),
      ),
      http.post(api("/workspaces/wsp_1/projects"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(project({ status: "onboarding" }), { status: 201 });
      }),
    );
    renderAt("/", [
      { path: "/", element: <OnboardDialog workspaceId="wsp_1" open onOpenChange={() => {}} /> },
      { path: "/w/:ws/projects/:id", element: <p>project page</p> },
    ]);
    await userEvent.click(await screen.findByRole("button", { name: /acme\/crm/ }));
    await waitFor(() => expect(screen.getByLabelText("Branch")).toHaveValue("main"));
    await userEvent.click(screen.getByRole("button", { name: "Add another repo" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add" }));
    await userEvent.click(screen.getByRole("button", { name: "Make acme/backend the main repo" }));
    expect(screen.getByLabelText("Repository")).toHaveValue("acme/backend");
    const others = screen.getByRole("switch", { name: "Allow other users to use Kohda in this project" });
    expect(others).not.toBeChecked(); // the team only, unless they say so
    await userEvent.click(others);
    await waitFor(() => expect(screen.getByRole("button", { name: "Start" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByText("project page")).toBeInTheDocument();
    expect(sent).toEqual({
      openToUsers: true,
      repo: "acme/backend",
      branch: "main",
      others: [{ repo: "acme/crm", branch: "main" }],
    });
  });

  it("asks to connect GitHub first", async () => {
    server.use(
      http.get(api("/workspaces/wsp_1/github/repos"), () =>
        HttpResponse.json(
          { error: { code: "github_not_connected", message: "Connect GitHub first." } },
          { status: 409 },
        ),
      ),
    );
    renderAt("/", [
      { path: "/", element: <OnboardDialog workspaceId="wsp_1" open onOpenChange={() => {}} /> },
    ]);
    expect(await screen.findByRole("link", { name: "Connect GitHub" })).toHaveAttribute(
      "href",
      expect.stringContaining("/connections/github/start"),
    );
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });
});

const review = (): ProfileReview => {
  const profile = {
    version: 1,
    name: "Todo",
    summary: "Todo is a to-do app.",
    domain: { label: "task management", confidence: "high" as const, why: "README" },
    audience: "Small teams",
    features: [{ title: "Tasks", summary: "with due dates" }],
    stack: {
      languages: [{ name: "TypeScript", files: 9, share: 1 }],
      frameworks: ["Express"],
      manifests: [],
      entry_points: [],
      folders: [],
    },
    endpoints: [
      {
        method: "GET",
        path: "/api/tasks",
        summary: "List tasks",
        change: false,
        inputs: "",
        file: "tasks.ts",
        line: 4,
        source: "found" as const,
        framework: "Express",
        blocked: false,
      },
      {
        method: "POST",
        path: "/api/tasks",
        summary: "Add a task",
        change: true,
        inputs: "title",
        file: "tasks.ts",
        line: 5,
        source: "found" as const,
        framework: "Express",
        blocked: false,
      },
      {
        method: "POST",
        path: "/api/auth/login",
        summary: "Sign in",
        change: true,
        inputs: "",
        file: "",
        line: null,
        source: "inferred" as const,
        framework: "",
        blocked: true,
      },
    ],
    entities: [],
    pages: [],
    agent_md: "",
    skills: [],
    blocked_paths: [],
    prompt_ideas: ["Where are tasks created?"],
    colours: { found: false, light: {}, dark: {}, font: "", note: "No web frontend found." },
    read_partly: false,
    notes: [],
  };
  const stored = {
    id: "prf_1",
    runId: "run_1",
    commitSha: "a1b2c3d",
    createdAt: "2026-12-24T10:00:00Z",
    approvedAt: null,
    editedAt: null,
    profile,
    generated: profile,
    edits: {},
    switches: { "GET /api/tasks": true, "POST /api/tasks": false, "POST /api/auth/login": false },
  };
  return { latest: stored, approved: null, changes: { first: true } };
};

describe("ReviewPanel", () => {
  it("saves the owner's edits, then approves", async () => {
    const calls: { method: string; body: unknown }[] = [];
    server.use(
      http.patch(api("/workspaces/wsp_1/projects/prj_1/profiles/prf_1"), async ({ request }) => {
        calls.push({ method: "PATCH", body: await request.json() });
        return HttpResponse.json(review().latest);
      }),
      http.post(api("/workspaces/wsp_1/projects/prj_1/profiles/prf_1/approve"), () => {
        calls.push({ method: "POST", body: null });
        return HttpResponse.json(project({ status: "ready", approvedProfileId: "prf_1" }));
      }),
    );
    renderAt("/", [
      {
        path: "/",
        element: (
          <ReviewPanel workspaceId="wsp_1" projectId="prj_1" review={review()} canEdit runActive={false} />
        ),
      },
    ]);
    expect(screen.queryByLabelText("What the app is")).not.toBeInTheDocument(); // closed until it's picked
    await userEvent.click(screen.getByRole("tab", { name: "Summary" }));
    const summary = screen.getByLabelText("What the app is");
    await userEvent.clear(summary);
    await userEvent.type(summary, "Our team's to-do app.");
    await userEvent.click(screen.getByRole("tab", { name: /Endpoints/ }));
    expect(within(screen.getByRole("tabpanel")).getByText("inferred")).toBeInTheDocument();
    expect(
      screen.getByRole("switch", { name: "Allow POST /api/auth/login in the chat panel" }),
    ).toBeDisabled();
    await userEvent.click(screen.getByRole("switch", { name: "Allow POST /api/tasks in the chat panel" }));
    await userEvent.click(screen.getByRole("button", { name: "Looks right" }));
    await waitFor(() => expect(calls.map((c) => c.method)).toEqual(["PATCH", "POST"]));
    expect(calls[0]?.body).toMatchObject({
      summary: "Our team's to-do app.",
      endpointSwitches: { "POST /api/tasks": true, "GET /api/tasks": true },
    });
  });

  it("shows an app's own skills read-only, and saves only its switches", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.patch(api("/workspaces/wsp_1/projects/prj_1/profiles/prf_1"), async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(review().latest);
      }),
    );
    const data = { ...review(), access: ["1 new action: POST /reels"] };
    renderAt("/", [
      {
        path: "/",
        element: (
          <ReviewPanel workspaceId="wsp_1" projectId="prj_1" review={data} canEdit runActive={false} app />
        ),
      },
    ]);
    expect(screen.getByText("1 new action: POST /reels")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Summary" }));
    expect(screen.getByLabelText("What the app is")).toHaveAttribute("readonly");
    expect(screen.queryByRole("tab", { name: /Pages/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Actions/ }));
    await userEvent.click(screen.getByRole("switch", { name: "Allow POST /api/tasks in the chat panel" }));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(Object.keys(bodies[0] as object).sort()).toEqual(["allowDeletes", "endpointSwitches"]);
  });

  it("is read-only for members", async () => {
    renderAt("/", [
      {
        path: "/",
        element: (
          <ReviewPanel
            workspaceId="wsp_1"
            projectId="prj_1"
            review={review()}
            canEdit={false}
            runActive={false}
          />
        ),
      },
    ]);
    await userEvent.click(screen.getByRole("tab", { name: "Summary" }));
    expect(screen.getByLabelText("What the app is")).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Looks right" })).not.toBeInTheDocument();
  });
});

it("makes another repo the main one, also while onboarding runs", async () => {
  let sent: unknown = null;
  server.use(
    http.post(api("/workspaces/wsp_1/projects/prj_1/main"), async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json(project());
    }),
  );
  const p = project({ linked: [{ repo: "acme/backend", branch: "main", private: true }] });
  renderAt("/", [
    { path: "/", element: <LinkedRepos workspaceId="wsp_1" project={p} canManage runActive /> },
  ]);
  expect(screen.queryByText("acme/backend")).not.toBeInTheDocument(); // cards start closed
  await userEvent.click(screen.getByRole("button", { name: /Repos in this app/ }));
  await userEvent.click(screen.getByRole("button", { name: "Make acme/backend the main repo" }));
  await waitFor(() => expect(sent).toEqual({ repo: "acme/backend" }));
});

it("only takes a frame with the preview's own name for a preview", () => {
  const colours = { light: { accent: "#112233" }, dark: {} };
  expect(readPreview(previewName(colours))).toEqual({ colours });
  expect(readPreview(previewName(null))).toEqual({ colours: null });
  expect(readPreview("")).toBeNull();
  expect(readPreview("kohda-preview:{broken")).toEqual({ colours: null });
});

describe("BranchPicker", () => {
  const at = { workspaceId: "wsp_1", repo: "acme/todo", branch: "main", busy: false };

  it("changes the branch, and says what happens to the chatbot", async () => {
    let sent: unknown = null;
    server.use(
      http.get(api("/workspaces/wsp_1/github/repos/acme/todo/branches"), () =>
        HttpResponse.json({ defaultBranch: "main", branches: ["main", "dev"] }),
      ),
      http.post(api("/workspaces/wsp_1/projects/prj_1/runs"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(run(), { status: 201 });
      }),
    );
    const approved = project({ approvedProfileId: "prf_1" });
    renderAt("/", [{ path: "/", element: <BranchPicker {...at} project={approved} canManage /> }]);
    await userEvent.click(screen.getByRole("button", { name: "Change the branch of acme/todo, now main" }));
    expect(screen.getByText(/Your chatbot then uses them by itself/)).toBeInTheDocument();
    const change = screen.getByRole("button", { name: "Change branch" });
    const list = screen.getByLabelText("Branch of acme/todo");
    await waitFor(() => expect(list).toBeEnabled());
    expect(change).toBeDisabled(); // still the same one
    await userEvent.selectOptions(list, "dev");
    await userEvent.click(change);
    await waitFor(() => expect(sent).toEqual({ repo: "acme/todo", branch: "dev" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("only shows it to members", () => {
    renderAt("/", [{ path: "/", element: <BranchPicker {...at} project={project()} canManage={false} /> }]);
    expect(screen.getByText("main")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
