import { BookOpen, Code2, Lightbulb, ListChecks, Mail, Sparkles, type LucideIcon } from "lucide-react";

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
