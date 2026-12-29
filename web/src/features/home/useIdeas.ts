import {
  CalendarDays,
  FileSignature,
  FolderGit2,
  HardDrive,
  Hash,
  Inbox,
  type LucideIcon,
  Mailbox,
  UserPlus,
  Users,
} from "lucide-react";

import type { ConnectionApp } from "@/api/types";
import type { PromptIdea } from "@/features/home/promptIdeas";
import { GOAL_IDEAS, STARTER_IDEAS } from "@/features/home/promptIdeas";
import { useConnectionsQuery } from "@/features/connections/connectionsApi";

const idea = (icon: LucideIcon, title: string, prompt: string): PromptIdea => ({ icon, title, prompt });

// Supabase and Firebase serve one project each: their questions belong in that project's chat.
type IdeaApp = Exclude<ConnectionApp, "supabase" | "firebase">;
const BY_APP: Record<IdeaApp, PromptIdea> = {
  google_calendar: idea(
    CalendarDays,
    "My day",
    "What's on my calendar today and tomorrow? Flag anything that overlaps.",
  ),
  gmail: idea(Inbox, "Unread email", "Summarize my unread email from the last 2 days, most important first."),
  google_drive: idea(
    HardDrive,
    "Find a document",
    "Find my most recent documents in Drive about a topic I'll tell you, and summarize them.",
  ),
  github: idea(
    FolderGit2,
    "My repos",
    "List my GitHub repositories updated this month and what changed in each.",
  ),
  followupboss: idea(
    UserPlus,
    "New leads",
    "Who are my newest leads in Follow Up Boss, and who haven't I followed up with yet?",
  ),
  lofty: idea(Users, "Lofty leads", "Show my most recent Lofty leads and anything that needs a follow-up."),
  lob: idea(
    Mailbox,
    "Mail a postcard",
    "Help me write a postcard and show me a free proof. Ask me who it goes to and what it should say.",
  ),
  dotloop: idea(
    FileSignature,
    "My loops",
    "Which of my dotloop loops changed this week, and what tasks are still open?",
  ),
  slack: idea(Hash, "Slack catch-up", "What did I miss in Slack today? Anything that mentions me first."),
  outlook_calendar: idea(
    CalendarDays,
    "My Outlook day",
    "What's on my Outlook calendar today and tomorrow? Flag anything that overlaps.",
  ),
  outlook_mail: idea(
    Inbox,
    "Unread Outlook email",
    "Summarize my unread Outlook email from the last 2 days, most important first.",
  ),
  onedrive: idea(
    HardDrive,
    "Find a OneDrive file",
    "Find my most recent files in OneDrive about a topic I'll tell you, and summarize them.",
  ),
};
const ORDER: IdeaApp[] = [
  "google_calendar",
  "gmail",
  "followupboss",
  "lofty",
  "dotloop",
  "lob",
  "slack",
  "google_drive",
  "outlook_calendar",
  "outlook_mail",
  "onedrive",
  "github",
];

/** Six prompt ideas: the apps the person connected, then what they said they want Kohda for, then the starters. */
export function useIdeas(workspaceId: string, goals: string[] = []): PromptIdea[] {
  const { data } = useConnectionsQuery(workspaceId);
  const on = new Set<string>((data ?? []).filter((c) => c.account).map((c) => c.provider));
  const wanted = goals.flatMap((g) => GOAL_IDEAS[g] ?? []);
  const all = [...ORDER.filter((app) => on.has(app)).map((app) => BY_APP[app]), ...wanted, ...STARTER_IDEAS];
  return all.filter((x, i) => all.findIndex((y) => y.title === x.title) === i).slice(0, 6);
}
