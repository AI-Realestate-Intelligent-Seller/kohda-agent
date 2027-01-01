import type { About, ConnectionApp } from "@/api/types";

/** The choices in the welcome questions. Goals are also keys of GOAL_IDEAS (features/home/promptIdeas.ts). */
export const ROLES = [
  "Founder or owner",
  "Manager",
  "Developer",
  "Designer",
  "Sales",
  "Marketing",
  "Operations",
  "Student",
];

export const CODING: { value: About["coding"]; label: string; text: string }[] = [
  { value: "none", label: "I don't code", text: "Kohda explains things in plain words" },
  { value: "some", label: "I know some", text: "A mix of plain words and detail" },
  { value: "developer", label: "I'm a developer", text: "Kohda can go straight to the technical part" },
];

export const INDUSTRIES = [
  "Software and technology",
  "Real estate",
  "Retail and online stores",
  "Healthcare",
  "Finance and insurance",
  "Education",
  "Marketing and media",
  "Legal",
  "Construction and trades",
  "Restaurants and travel",
  "Nonprofit",
];

export const GOALS = [
  "Build or change an app",
  "Email and calendar",
  "Leads and customers",
  "Writing and content",
  "Research and reports",
  "Automate repeat work",
];
export const MAX_GOALS = 3;

/** Apps Kohda can connect today, by the name shown in the question. */
export const CONNECTS: Record<string, ConnectionApp> = {
  Gmail: "gmail",
  "Google Calendar": "google_calendar",
  "Google Drive": "google_drive",
  GitHub: "github",
  Slack: "slack",
  "Follow Up Boss": "followupboss",
  Lofty: "lofty",
  Lob: "lob",
  dotloop: "dotloop",
};
const REAL_ESTATE = ["Follow Up Boss", "Lofty", "dotloop", "Lob"];
const COMMON = ["Gmail", "Google Calendar", "Google Drive", "GitHub", "Slack"];
const LATER = [
  "Microsoft 365",
  "WhatsApp",
  "Notion",
  "Trello",
  "Jira",
  "HubSpot",
  "Salesforce",
  "Shopify",
  "QuickBooks",
  "Figma",
];

export const toolsFor = (industry: string) =>
  industry === "Real estate" ? [...REAL_ESTATE, ...COMMON, ...LATER] : [...COMMON, ...LATER];

export const TEAM_SIZES = [
  { value: "1", label: "Just me" },
  { value: "2-5", label: "2–5" },
  { value: "6-20", label: "6–20" },
  { value: "21-100", label: "21–100" },
  { value: "100+", label: "More than 100" },
];

export type Step =
  | { kind: "connect"; app: ConnectionApp; title: string; text: string }
  | { kind: "repo"; title: string; text: string }
  | { kind: "invite"; title: string; text: string };

const WHY: Partial<Record<ConnectionApp, string>> = {
  gmail: "Search your mail, write drafts and send. You confirm every email.",
  google_calendar: "See your day and add events after you confirm.",
  google_drive: "Find and read your documents.",
  github: "Read your repositories, so Kohda can work on your app.",
  slack: "Chat with Kohda in Slack and catch up on messages.",
  followupboss: "See your leads and add new ones after you confirm.",
  lofty: "See your leads and team.",
  lob: "Mail postcards and letters from your own account after you confirm.",
  dotloop: "Follow your loops and their tasks.",
};

/** Up to four things to do first, from their answers. An app they want to build comes first. */
export function firstSteps(about: Partial<About> | undefined, teamSize?: string): Step[] {
  const goals = about?.goals ?? [];
  const tools = about?.tools ?? [];
  const apps = new Set<ConnectionApp>();
  const steps: Step[] = [];
  const building = goals.includes("Build or change an app") || about?.coding === "developer";
  if (building) {
    apps.add("github");
    steps.push({
      kind: "repo",
      title: "Add your app",
      text: "Give Kohda your GitHub repo. It learns the app, then helps you change it.",
    });
  }
  for (const t of tools) if (CONNECTS[t]) apps.add(CONNECTS[t]);
  if (goals.includes("Email and calendar")) apps.add("gmail").add("google_calendar");
  const name = (app: ConnectionApp) => Object.keys(CONNECTS).find((k) => CONNECTS[k] === app) ?? app;
  const connects = [...apps].map((app): Step => ({
    kind: "connect",
    app,
    title: `Connect ${name(app)}`,
    text: WHY[app] ?? "",
  }));
  const invite: Step[] =
    teamSize && teamSize !== "1"
      ? [{ kind: "invite", title: "Invite your team", text: "They get their own chats in this workspace." }]
      : [];
  // connecting GitHub comes before adding a repo from it
  const [github, rest] = building ? [connects.slice(0, 1), connects.slice(1)] : [[], connects];
  const all = [
    ...github,
    ...steps,
    ...rest.slice(0, 4 - github.length - steps.length - invite.length),
    ...invite,
  ];
  return all.length ? all : [{ kind: "connect", app: "gmail", title: "Connect Gmail", text: WHY.gmail! }];
}
