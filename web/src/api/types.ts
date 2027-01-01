/** Shapes of Kohda's API answers (src/kohda/cloud/routes/views.py and src/kohda/chat/*). */

export type Role = "owner" | "admin" | "member";

export type User = { id: string; email: string; name: string; avatarUrl: string | null };

export type Workspace = { id: string; name: string; role: Role; createdAt: string; teamSize?: string };

export type Member = User & { role: Role; joinedAt: string };

/** Invites carry the role the person will have; the owner is never invited. */
export type InviteRole = "admin" | "member";

export type Invite = {
  id: string;
  email: string;
  role: InviteRole;
  invitedBy: string | null;
  createdAt: string;
  expiresAt: string;
};

/** POST /workspaces/{id}/invites: `emailed` is false when mail is off; `link` can be sent another way. */
export type InviteResult = { invite: Invite; emailed: boolean; link: string };

/** GET /invites/{token}: what an invite link is for (no sign-in needed). */
export type InviteInfo = {
  workspaceName: string;
  email: string;
  role: InviteRole;
  invitedBy: string | null;
  expiresAt: string;
};

/** A workspace's Kohda settings. A null limit means no limit. */
export type WorkspaceSettings = {
  messagesPerDay: number | null;
  messagesPerChat: number | null;
  webSearch: boolean;
  webFetch: boolean;
  sandbox: boolean;
  voice: boolean;
  images: boolean;
};

/** What someone said about themselves in the welcome questions (cloud/routes/onboarding.py). */
export type About = {
  role: string;
  coding: "" | "none" | "some" | "developer";
  industry: string;
  goals: string[];
  timeSink: string;
  tools: string[];
};

export type Me = {
  user: User & { onboarded?: boolean; termsAccepted?: boolean; about?: Partial<About> };
  workspaces: Workspace[];
};

/** Which sign-ins this Kohda has set up. */
export type Providers = { google: boolean; github: boolean; email?: boolean };

export type ChatStatus = {
  enabled: boolean;
  name: string;
  dailyLimit: number;
  usedToday: number;
  files?: boolean;
};

export type ThreadSummary = {
  id: string;
  title: string;
  updatedAt: string;
  bookmarked?: boolean;
  archived?: boolean;
};

/** An answer the person bookmarked: its first words, and the chat it's in. */
export type BookmarkedAnswer = { threadId: string; id: string; text: string; title: string };

export type ChatButton = {
  label: string;
  kind: "reply" | "open" | "copy" | "text" | "email" | "ask";
  value: string;
  subject?: string;
  to?: string;
};

/** A question with a box to answer it in, and likely answers to tap. */
export type AskedQuestion = { question: string; options?: string[] };

export type FileRef = { id?: string; name: string; mimeType: string };

export type Source = { title: string; url: string };

export type UserMessage = { role: "user"; id?: string; text: string; at: string; files?: FileRef[] };

export type AssistantMessage = {
  role: "assistant";
  /** The id of the question it answers. */
  id?: string;
  bookmarked?: boolean;
  text: string;
  at: string;
  steps: string[];
  buttons?: ChatButton[];
  /** Questions for the person (ask_questions): a box for each, while this is the newest answer. */
  ask?: { questions: AskedQuestion[]; skip?: string };
  sources?: Source[];
  images?: FileRef[];
  files?: FileRef[];
  /** Numbers of the project's coding tasks this answer started, moved on or read: shown as live cards. */
  codingTasks?: number[];
  /** Plans and tasks it started on the app's own coding desk (the SpaceMatch Hub's): followed in the app, live. */
  coding?: AppCoding[];
};

export type AppCoding =
  | { kind: "plan"; session: string; file: string; title: string; repo?: string }
  | { kind: "task"; id: string; number?: number | null; title: string };

export type Message = UserMessage | AssistantMessage;

export type PendingChange = {
  id: string;
  label: string;
  summary: string;
  fields: [string, string][];
  /** In an app's chat panel: the call the app's page makes; reads (auto) run without a Confirm card. */
  browser?: { method: string; path: string; body?: unknown };
  auto?: boolean;
};

/** The project a chat is about (standalone Kohda, Phase 3), or null for a plain chat. */
export type ThreadProject = { id: string; name: string; repo: string };

export type Thread = {
  id: string;
  title: string;
  bookmarked?: boolean;
  archived?: boolean;
  messages: Message[];
  pending: PendingChange[];
  project?: ThreadProject | null;
  /** The agent the chat was started with. removed: it can be read, but not continued. */
  agent?: { id: string; name: string; removed: boolean } | null;
  /** The project whose coding tasks the live cards show: the chat's own, or Kohda's own code in a plain chat. */
  codingProjectId?: string | null;
};

/** What Kohda has written so far while an answer streams in. */
export type Live = { text: string; steps: string[] };

/** A file in the workspace: attached by the person ("upload") or made by Kohda ("kohda"). */
export type StoredFile = {
  id: string;
  name: string;
  mimeType: string;
  size: number;
  source: "upload" | "kohda";
  createdAt: string;
};

/** What a question carries for each attached file. */
export type Attachment = { id: string; name: string; mimeType: string; size?: number };

/** One app a person can connect in a workspace (GET /workspaces/{id}/connections). account: null = not connected. */
/** Apps Kohda can connect. */
export type ConnectionApp =
  | "gmail"
  | "google_calendar"
  | "google_drive"
  | "github"
  | "followupboss"
  | "lofty"
  | "lob"
  | "dotloop"
  | "slack"
  | "supabase"
  | "firebase"
  | "outlook_mail"
  | "outlook_calendar"
  | "onedrive";
/** Apps the Hub links to that Kohda can't connect yet. */
export type SoonApp =
  "connectmls" | "showingtime" | "rezen" | "zenlist" | "giraffe360" | "canva" | "crexi" | "costar";
export type Connection = {
  provider: ConnectionApp | SoonApp;
  /** What it signs in with: Google's three apps share "google", Microsoft's "microsoft". */
  group: string;
  /** oauth: Connect goes to the app's sign-in · key: paste an API key · soon: not connectable yet. */
  kind: "oauth" | "key" | "soon";
  /** For a key: where to find it. */
  help: string;
  /** What a second, optional key is for (Lob: the test key, then the live one). */
  second?: string;
  label: string;
  what: string;
  available: boolean;
  /** The connected account (with several: the default one). */
  account: string | null;
  connectedAt: string | null;
  /** Google's and Microsoft's apps can each hold several accounts, the default first in `accounts`. */
  several: boolean;
  /** GitHub: its page where the person gives Kohda access to their organizations. */
  orgAccess?: string;
  /** Its access stopped working (it couldn't be refreshed): connect it again. */
  reconnect?: boolean;
  accounts: { account: string; default: boolean; connectedAt: string; reconnect?: boolean }[];
};

/** A Slack workspace the bot was added to (GET /workspaces/{id}/slack). byHand: set in the server settings. */
export type SlackTeam = {
  teamId: string | null;
  teamName: string;
  installedBy: string | null;
  welcomed: number | null;
  createdAt: string | null;
  byHand: boolean;
};
export type SlackSetup = {
  canConnect: boolean;
  redirectUri: string;
  eventsUrl: string;
  actionsUrl: string;
  commandsUrl: string;
  workspaces: SlackTeam[];
};
