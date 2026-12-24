import {
  CalendarDays,
  FileSignature,
  FolderGit2,
  HardDrive,
  Hash,
  Inbox,
  type LucideIcon,
  UserPlus,
  Users,
} from "lucide-react";

import type { ConnectionApp } from "@/api/types";
import type { PromptIdea } from "@/features/home/promptIdeas";
import { STARTER_IDEAS } from "@/features/home/promptIdeas";
import { useConnectionsQuery } from "@/features/connections/connectionsApi";

const idea = (icon: LucideIcon, title: string, prompt: string): PromptIdea => ({ icon, title, prompt });

const BY_APP: Record<ConnectionApp, PromptIdea> = {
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
  dotloop: idea(
    FileSignature,
    "My loops",
    "Which of my dotloop loops changed this week, and what tasks are still open?",
  ),
  slack: idea(Hash, "Slack catch-up", "What did I miss in Slack today? Anything that mentions me first."),
};
const ORDER: ConnectionApp[] = [
  "google_calendar",
  "gmail",
  "followupboss",
  "lofty",
  "dotloop",
  "slack",
  "google_drive",
  "github",
];

/** Prompt ideas for this workspace: ones for the apps the person connected first, then the starters (six in all). */
export function useIdeas(workspaceId: string): PromptIdea[] {
  const { data } = useConnectionsQuery(workspaceId);
  const on = new Set<string>((data ?? []).filter((c) => c.account).map((c) => c.provider));
  return [...ORDER.filter((app) => on.has(app)).map((app) => BY_APP[app]), ...STARTER_IDEAS].slice(0, 6);
}
