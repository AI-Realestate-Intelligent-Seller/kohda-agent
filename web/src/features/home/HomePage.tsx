import { FolderGit2, GitBranch, type LucideIcon, Mail } from "lucide-react";

import { useState } from "react";
import { useSearchParams } from "react-router";

import { ProjectPicker } from "@/features/chat/ProjectPicker";
import { OnboardDialog } from "@/features/projects/OnboardDialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useMeQuery } from "@/features/auth/authApi";
import { useChatStatusQuery } from "@/features/chat/chatApi";
import { Composer } from "@/features/chat/Composer";
import { useAsk } from "@/features/chat/useAsk";
import { PromptIdeas } from "@/features/home/PromptIdeas";
import { useIdeas } from "@/features/home/useIdeas";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

function greeting(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

const NEXT: { icon: LucideIcon; title: string; text: string }[] = [
  {
    icon: GitBranch,
    title: "Connect GitHub",
    text: "Let Kohda read your repositories and open pull requests.",
  },
  { icon: Mail, title: "Connect Google", text: "Calendar, Gmail and Drive, with your OK on every change." },
];

export function HomePage() {
  const workspace = useCurrentWorkspace();
  const { data: me } = useMeQuery();
  const { data: status } = useChatStatusQuery({ workspaceId: workspace.id });
  const [search] = useSearchParams();
  const [onboarding, setOnboarding] = useState(false);
  const manager = workspace.role === "owner" || workspace.role === "admin";
  const { ask, voice, answering } = useAsk(workspace.id, null, search.get("project"));
  const ideas = useIdeas(workspace.id);
  const first = me?.user.name.split(" ")[0];
  const left = status && status.dailyLimit > 0 ? status.dailyLimit - status.usedToday : null;

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-3xl px-4 py-12 md:py-20">
        <h1 className="text-3xl font-semibold tracking-tight">
          {greeting(new Date().getHours())}
          {first ? `, ${first}` : ""}
        </h1>
        <p className="mt-2 text-muted-foreground">
          You're in <span className="font-medium text-foreground">{workspace.name}</span>. What should we work
          on?
        </p>

        <div className="mt-8 flex flex-wrap items-start justify-between gap-x-2">
          <ProjectPicker workspaceId={workspace.id} disabled={answering} />
          {manager && (
            <>
              <Button className="mb-2" variant="outline" onClick={() => setOnboarding(true)}>
                <FolderGit2 aria-hidden /> Onboard a repo
              </Button>
              <OnboardDialog workspaceId={workspace.id} open={onboarding} onOpenChange={setOnboarding} />
            </>
          )}
        </div>
        <Composer
          workspaceId={workspace.id}
          onSend={ask}
          onVoice={voice}
          disabled={answering || status?.enabled === false}
          autoFocus
        />
        <div className="mt-2 flex justify-between text-xs text-muted-foreground">
          <span>
            {status?.enabled === false
              ? "Kohda's AI isn't set up on this server yet."
              : "Enter to send · Shift+Enter for a new line · drop files to attach"}
          </span>
          {left !== null && <span>{left} questions left today</span>}
        </div>

        <h2 className="mt-12 mb-3 text-sm font-medium">Try asking</h2>
        <PromptIdeas ideas={ideas} onPick={ask} disabled={answering} />

        <h2 className="mt-12 mb-3 text-sm font-medium">Coming next</h2>
        <ul className="grid gap-2.5 sm:grid-cols-2">
          {NEXT.map(({ icon: Icon, title, text }) => (
            <li key={title} className="rounded-xl border border-dashed p-3.5">
              <div className="flex items-center justify-between">
                <Icon className="size-4 text-muted-foreground" aria-hidden />
                <Badge variant="secondary" className="text-[10px]">
                  Soon
                </Badge>
              </div>
              <p className="mt-2 text-sm font-medium">{title}</p>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{text}</p>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
