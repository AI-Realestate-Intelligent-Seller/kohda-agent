import { FolderGit2 } from "lucide-react";

import { useState } from "react";
import { useSearchParams } from "react-router";

import { AgentPicker } from "@/features/agents/AgentPicker";
import { ProjectPicker } from "@/features/chat/ProjectPicker";
import { OnboardDialog } from "@/features/projects/OnboardDialog";
import { Button } from "@/components/ui/button";
import { useMeQuery } from "@/features/auth/authApi";
import { useChatStatusQuery } from "@/features/chat/chatApi";
import { Composer } from "@/features/chat/Composer";
import { useAsk } from "@/features/chat/useAsk";
import { ConnectApps } from "@/features/connections/ConnectApps";
import { useConnectedNotice } from "@/features/connections/useConnectedNotice";
import { FirstSteps } from "@/features/onboarding/FirstSteps";
import { PromptIdeas } from "@/features/home/PromptIdeas";
import { useIdeas } from "@/features/home/useIdeas";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

function greeting(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export function HomePage() {
  const workspace = useCurrentWorkspace();
  const { data: me } = useMeQuery();
  const { data: status } = useChatStatusQuery({ workspaceId: workspace.id });
  const [search] = useSearchParams();
  const [onboarding, setOnboarding] = useState(false);
  const manager = workspace.role === "owner" || workspace.role === "admin";
  const projectId = search.get("project");
  const agentId = projectId ? null : search.get("agent"); // a chat has a project or an agent
  const { ask, voice, answering } = useAsk(workspace.id, null, projectId, agentId);
  const ideas = useIdeas(workspace.id, me?.user.about?.goals);
  useConnectedNotice(workspace.id); // back from connecting an app below
  const first = me?.user.name.split(" ")[0];
  const left = status && status.dailyLimit > 0 ? status.dailyLimit - status.usedToday : null;

  return (
    <div className="relative h-full overflow-y-auto">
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
          <div className="flex flex-wrap gap-2">
            <ProjectPicker workspaceId={workspace.id} disabled={answering} />
            <AgentPicker workspaceId={workspace.id} disabled={answering} />
          </div>
          {manager && (
            <>
              <Button className="mb-2" variant="outline" onClick={() => setOnboarding(true)}>
                <FolderGit2 aria-hidden /> Onboard your agent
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

        <FirstSteps
          workspace={workspace}
          about={me?.user.about}
          onOnboardRepo={() => setOnboarding(true)}
          className="mt-10"
        />

        <h2 className="mt-12 mb-3 text-sm font-medium">Try asking</h2>
        <PromptIdeas ideas={ideas} onPick={ask} disabled={answering} />
        <ConnectApps workspaceId={workspace.id} className="mt-8" />
      </div>
    </div>
  );
}
