/** Projects (Phase 3): a GitHub repo onboarded into the workspace, as Kohda's API sends it. */

export type ProjectStatus = "onboarding" | "draft" | "review" | "ready" | "failed";
export type RunStatus = "queued" | "running" | "needs_review" | "failed" | "cancelled" | "interrupted";
export type StepState = "pending" | "running" | "done" | "failed" | "skipped";

export type RunStep = {
  name: "access" | "download" | "map" | "read" | "profile" | "index";
  state: StepState;
  detail: string;
  startedAt: string | null;
  finishedAt: string | null;
};

export type Run = {
  id: string;
  status: RunStatus;
  branch: string;
  commitSha: string | null;
  steps: RunStep[];
  stats: {
    /** This run changes one of the repos to another branch. */
    switch?: { repo: string; from: string; to: string; use: boolean };
    /** With several repos: the commit each was read at. */
    repos?: { repo: string; branch: string; sha: string }[];
    download?: { filesKept: number; skippedSecret: number; skippedBinary: number; skippedLarge: number };
    index?: { files: number; pieces: number; leftOut: string[]; leftOutCount: number; redactedLines: number };
    read?: { parts: number; files: number; unreadImportant: string[] };
  };
  costUsd: number;
  inputTokens: number;
  outputTokens: number;
  modelCalls: number;
  error: string | null;
  createdAt: string;
  finishedAt: string | null;
};

export type Project = {
  id: string;
  name: string;
  repo: string;
  private: boolean;
  branch: string;
  status: ProjectStatus;
  latestProfileId: string | null;
  approvedProfileId: string | null;
  createdAt: string;
  updatedAt: string;
  latestRun: Run | null;
  summary: string | null;
  domain: string | null;
  promptIdeas: string[];
  runs?: Run[];
  /** A public website: Kohda saw it has no data and no sign-in, and learned it by itself. */
  website?: boolean;
  /** The project's other repos (a frontend and its backend), read with the main one. */
  linked?: LinkedRepo[];
  /** app = no repository: the app sends Kohda its own description. */
  kind?: "repo" | "app";
  appUrl?: string;
  packAt?: string | null;
};

/** What an app's server asks for when it sends its admin to /connect-app. */
export type ConnectApp = { name: string; appUrl: string; callback: string; state: string; challenge: string };

export type LinkedRepo = { repo: string; branch: string; private: boolean };
export type RepoSuggestion = LinkedRepo & { why: string };

export type Source = "found" | "inferred";

export type Endpoint = {
  method: string;
  path: string;
  summary: string;
  change: boolean;
  inputs: string;
  file: string;
  line: number | null;
  source: Source;
  framework: string;
  blocked: boolean;
};

export type Entity = {
  name: string;
  summary: string;
  fields: string[];
  file: string;
  line: number | null;
  source: Source;
};
export type Page = { route: string; summary: string; file: string; line: number | null; source: Source };
export type SkillFile = {
  name: string;
  title: string;
  description: string;
  endpoints: string[];
  body: string;
  staff_only?: boolean;
};

export type ProjectProfile = {
  version: number;
  name: string;
  summary: string;
  domain: { label: string; confidence: "low" | "medium" | "high"; why: string };
  audience: string;
  features: { title: string; summary: string }[];
  stack: {
    languages: { name: string; files: number; share: number }[];
    frameworks: string[];
    manifests: string[];
    entry_points: string[];
    folders: { path: string; files: number }[];
  };
  endpoints: Endpoint[];
  entities: Entity[];
  pages: Page[];
  agent_md: string;
  skills: SkillFile[];
  blocked_paths: string[];
  prompt_ideas: string[];
  colours: {
    found: boolean;
    light: Record<string, string>;
    dark: Record<string, string>;
    font: string;
    note: string;
  };
  read_partly: boolean;
  notes: string[];
};

export type StoredProfile = {
  id: string;
  runId: string | null;
  commitSha: string | null;
  createdAt: string;
  approvedAt: string | null;
  editedAt: string | null;
  profile: ProjectProfile;
  generated: ProjectProfile;
  edits: Partial<{ summary: string; domain: string; prompt_ideas: string[]; skills: SkillFile[] }>;
  switches: Record<string, boolean>;
  /** Deletes allowed, and blocked endpoints may be switched on. */
  allowDeletes?: boolean;
};

export type ProfileChanges =
  | { first: true }
  | {
      first: false;
      summaryChanged: boolean;
      oldSummary: string;
      endpointsAdded: string[];
      endpointsRemoved: string[];
      endpointsChanged: string[];
      entitiesAdded: string[];
      entitiesRemoved: string[];
      pagesAdded: string[];
      pagesRemoved: string[];
    };

export type ProfileReview = {
  latest: StoredProfile;
  approved: StoredProfile | null;
  changes: ProfileChanges | null;
  /** An app's new files: what Kohda could do with them that it couldn't before. */
  access?: string[];
};

export type GithubRepo = {
  fullName: string;
  private: boolean;
  defaultBranch: string;
  description: string;
  pushedAt: string | null;
};

/** Is the chatbot in the project's code, and the newest task that takes it out before the project is deleted. */
export type Removal = {
  chatbot: boolean;
  task: { taskId: string; number: number; status: string; error: string | null; updatedAt: string } | null;
};

export type ProfileEdits = {
  summary?: string;
  domain?: string;
  promptIdeas?: string[];
  skills?: SkillFile[];
  endpointSwitches?: Record<string, boolean>;
  allowDeletes?: boolean;
  /** The owner's say on whether this is a public website. */
  website?: boolean;
};

export const ACTIVE_RUN: RunStatus[] = ["queued", "running"];
export const isActive = (run: Run | null | undefined) => !!run && ACTIVE_RUN.includes(run.status);
