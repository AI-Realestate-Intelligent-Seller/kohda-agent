import {
  BarChart3,
  BookOpen,
  Code2,
  FileText,
  Lightbulb,
  ListChecks,
  Mail,
  Sparkles,
  Users,
  type LucideIcon,
} from "lucide-react";

export type PromptIdea = { icon: LucideIcon; title: string; prompt: string };

/**
 * Starter ideas for a workspace with nothing connected yet. Connected apps (Phase 2) and onboarded projects (Phase 3)
 * will add their own, from Kohda's API.
 */
export const STARTER_IDEAS: PromptIdea[] = [
  {
    icon: Lightbulb,
    title: "Plan a feature",
    prompt:
      "Help me plan a new feature: ask me what it should do, then break it into small steps I can build.",
  },
  {
    icon: Code2,
    title: "Review some code",
    prompt: "I'll paste some code. Review it for bugs, unclear names and simpler ways to write it.",
  },
  {
    icon: Mail,
    title: "Draft an email",
    prompt: "Help me write a short, friendly email. Ask me who it's for and what it should say.",
  },
  {
    icon: ListChecks,
    title: "Organise my week",
    prompt: "Help me turn my to-dos for this week into a realistic plan, most important first.",
  },
  {
    icon: BookOpen,
    title: "Explain a concept",
    prompt: "Explain a technical concept to me simply, with an example. Ask me which one.",
  },
  {
    icon: Sparkles,
    title: "What can you do?",
    prompt: "What can you help me with in this workspace, and what's coming next?",
  },
];

/** By goal in the welcome questions (features/onboarding/questions.ts). */
export const GOAL_IDEAS: Record<string, PromptIdea[]> = {
  "Build or change an app": [STARTER_IDEAS[0]!],
  "Email and calendar": [STARTER_IDEAS[2]!, STARTER_IDEAS[3]!],
  "Leads and customers": [
    {
      icon: Users,
      title: "Follow up with a lead",
      prompt:
        "Help me write a follow-up to a lead who went quiet. Ask me who they are and what we last talked about.",
    },
  ],
  "Writing and content": [
    {
      icon: FileText,
      title: "Write a post",
      prompt:
        "Help me write a post about my work. Ask me who it's for, where it goes and the one thing it should say.",
    },
  ],
  "Research and reports": [
    {
      icon: BarChart3,
      title: "Research a topic",
      prompt:
        "Research a topic for me and write a one-page summary with sources. Ask me what I need to decide.",
    },
  ],
  "Automate repeat work": [
    {
      icon: ListChecks,
      title: "Find work to hand over",
      prompt:
        "Ask me about the tasks I repeat every week, then tell me which ones you can take over and how.",
    },
  ],
};
