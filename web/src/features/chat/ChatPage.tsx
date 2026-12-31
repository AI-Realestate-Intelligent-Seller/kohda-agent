import {
  AlertCircle,
  Bot,
  Files,
  FolderGit2,
  MessageCircleQuestion,
  Plus,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { toast } from "sonner";

import { useAppDispatch, useAppSelector } from "@/app/hooks";
import { errorMessage } from "@/api/errors";
import { FullPageSpinner } from "@/components/common/FullPageSpinner";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useMeQuery } from "@/features/auth/authApi";
import {
  useCancelChangeMutation,
  useChatStatusQuery,
  useMarkAnswerMutation,
  useThreadQuery,
} from "@/features/chat/chatApi";
import {
  confirmChange,
  errorDismissed,
  openedHandled,
  selectChat,
  stopAnswer,
} from "@/features/chat/chatSlice";
import { ChatOptions } from "@/features/chat/ChatOptions";
import { AgentPicker } from "@/features/agents/AgentPicker";
import { useAgentsQuery } from "@/features/agents/agentsApi";
import { ProjectPicker } from "@/features/chat/ProjectPicker";
import { Composer } from "@/features/chat/Composer";
import { ConfirmCard } from "@/features/chat/ConfirmCard";
import { AssistantAnswer, MessageView, UserBubble } from "@/features/chat/MessageView";
import { codingCards, isEmptyAnswer } from "@/features/chat/messages";
import { handOff, peekHandOff } from "@/features/chat/typewriter";
import { useChatScroll } from "@/features/chat/useChatScroll";
import { newChatPath, useAsk } from "@/features/chat/useAsk";
import { FilesPanel } from "@/features/files/FilesPanel";
import { chatFiles } from "@/features/files/types";
import { PromptIdeas } from "@/features/home/PromptIdeas";
import { useIdeas } from "@/features/home/useIdeas";
import { projectName } from "@/features/projects/format";
import { useProjectQuery } from "@/features/projects/projectsApi";
import { ConnectApps } from "@/features/connections/ConnectApps";
import { useConnectedNotice } from "@/features/connections/useConnectedNotice";
import {
  fileOpened,
  filesPanelToggled,
  readAloudToggled,
  selectFilesPanel,
  selectReadAloud,
} from "@/features/settings/uiSlice";
import { messageKey, useReader } from "@/features/voice/reader";
import { KohdaFace } from "@/components/kohda/KohdaFace";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { WelcomeCard } from "@/features/panel/WelcomeCard";
import { inPanel, panelState, panelView, showWelcome, watchPanel } from "@/lib/panel";
import { previewView } from "@/lib/preview";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";

export function ChatPage() {
  const { threadId = null } = useParams();
  const [search] = useSearchParams();
  const workspace = useCurrentWorkspace();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const chat = useAppSelector(selectChat);
  // A new chat about a project (?project=…); an existing chat names its own project.
  const newProjectId = threadId ? null : search.get("project");
  const newAgentId = threadId || newProjectId ? null : search.get("agent");
  const { ask, edit, voice, answering, readIfWanted } = useAsk(
    workspace.id,
    threadId,
    newProjectId,
    newAgentId,
  );
  const inApp = inPanel();
  const preview = !!previewView(); // on the project's page: only this chat, no way to other pages
  const agents = useAgentsQuery(workspace.id, { skip: !newAgentId && !inApp });
  const manageAgents = !inApp || agents.currentData?.canManage === true;
  const picked = agents.currentData?.agents.find((a) => a.id === newAgentId);
  const starters = useIdeas(workspace.id);
  const project = useProjectQuery(
    { workspaceId: workspace.id, projectId: newProjectId ?? "" },
    { skip: !newProjectId },
  );
  useConnectedNotice(workspace.id); // back from connecting Google or GitHub in the chat
  const { data: me } = useMeQuery();
  const { data: status } = useChatStatusQuery({ workspaceId: workspace.id });
  const reader = useReader();
  const readAloud = useAppSelector(selectReadAloud);
  const panel = useAppSelector(selectFilesPanel);
  const wide = useMediaQuery("(min-width: 1024px)");
  const thread = useThreadQuery({ workspaceId: workspace.id, threadId: threadId ?? "" }, { skip: !threadId });
  const about = threadId
    ? (thread.data?.project ?? null)
    : project.currentData
      ? { id: project.currentData.id, name: project.currentData.name, repo: project.currentData.repo }
      : null;
  const withAgent = threadId
    ? (thread.data?.agent ?? null)
    : picked
      ? { id: picked.id, name: picked.name, removed: false }
      : null;
  const view = useSyncExternalStore(watchPanel, panelView);
  const app = panelState(); // the chat panel inside an app: about that app, without the team's pages
  const ideas = useMemo(() => {
    if (app?.promptIdeas?.length)
      return app.promptIdeas.map((prompt) => ({ icon: MessageCircleQuestion, title: prompt, prompt }));
    return newProjectId && project.currentData
      ? (project.currentData.promptIdeas.length
          ? project.currentData.promptIdeas
          : [`What is ${project.currentData.name} and how is it built?`, "Where is sign-in handled?"]
        ).map((prompt) => ({ icon: MessageCircleQuestion, title: prompt, prompt }))
      : starters;
  }, [app, newProjectId, project.currentData, starters]);
  const [cancel, cancelState] = useCancelChangeMutation();
  const [mark] = useMarkAnswerMutation();
  const target = decodeURIComponent(useLocation().hash.slice(1)); // a bookmarked answer: the chat opens at it

  const liveHere = chat.status !== "idle" && chat.threadId === threadId;
  // An edited message being answered: it and what came after it are on their way out.
  const editId = liveHere && chat.status === "answering" ? chat.editId : null;
  const messages = useMemo(() => {
    const all = threadId ? (thread.data?.messages ?? []) : [];
    const cut = editId ? all.findIndex((m) => m.id === editId) : -1;
    return cut < 0 ? all : all.slice(0, cut);
  }, [threadId, thread.data, editId]);
  const pending = useMemo(() => (threadId ? (thread.data?.pending ?? []) : []), [threadId, thread.data]);
  const { made, attached } = useMemo(() => chatFiles(messages), [messages]);
  const known = useMemo(() => [...made, ...attached], [made, attached]);
  const cards = useMemo(() => codingCards(messages), [messages]);
  const newest = messages.findLastIndex((m) => m.role === "assistant");
  const revealFrom = peekHandOff(threadId ?? null);
  const openFile = (id: string) => dispatch(fileOpened(id));

  const scroller = useChatScroll({
    chatKey: threadId ?? "new",
    sent: liveHere ? chat.question : null,
    answering: liveHere && chat.status === "answering",
    still: !!target,
  });
  const loaded = !!threadId && thread.data?.id === threadId;
  useEffect(() => {
    if (target && loaded) document.getElementById(target)?.scrollIntoView({ block: "start" });
  }, [target, loaded, threadId]);

  // In an app's chat panel, reads of the app run without a Confirm card: the app's page makes them, then Kohda goes on.
  const autoOnly = !liveHere && pending.length > 0 && pending.every((p) => p.auto);
  const autoKey = autoOnly ? pending.map((p) => p.id).join(",") : "";
  const ranAuto = useRef("");
  useEffect(() => {
    if (!autoKey || !threadId || ranAuto.current === autoKey) return;
    ranAuto.current = autoKey;
    void dispatch(confirmChange({ workspaceId: workspace.id, threadId, pending })).then((done) => {
      if (confirmChange.fulfilled.match(done)) {
        handOff(done.payload.id);
        readIfWanted(done.payload);
      }
    });
  }, [autoKey, threadId, workspace.id, pending, dispatch, readIfWanted]);

  // A new chat was just saved: show it at its own address.
  useEffect(() => {
    if (!chat.opened) return;
    if (!threadId) navigate(`/w/${workspace.id}/chat/${chat.opened}`, { replace: true }); // the chat keeps its project
    dispatch(openedHandled());
  }, [chat.opened, threadId, workspace.id, navigate, dispatch]);

  if (threadId && thread.isLoading) return <FullPageSpinner label="Opening the chat" />;
  if (threadId && thread.isError) {
    return (
      <div className="mx-auto max-w-xl p-8">
        <Alert variant="destructive">
          <AlertCircle className="size-4" />
          <AlertDescription>{errorMessage(thread.error)}</AlertDescription>
        </Alert>
      </div>
    );
  }

  const empty = !messages.length && !liveHere && !chat.opened;
  const confirm = () => {
    if (!threadId) return;
    reader.stop();
    void dispatch(confirmChange({ workspaceId: workspace.id, threadId, pending })).then((done) => {
      if (confirmChange.fulfilled.match(done)) {
        handOff(done.payload.id);
        readIfWanted(done.payload);
      }
    });
  };
  const first = me?.user.name.trim().split(/\s+/)[0];
  const limit = status?.dailyLimit ?? 0;
  const left = limit > 0 ? Math.max(0, limit - (status?.usedToday ?? 0)) : null;
  const onCancel = async () => {
    if (!threadId) return;
    await cancel({ workspaceId: workspace.id, threadId })
      .unwrap()
      .catch((e: unknown) => toast.error(errorMessage(e)));
  };
  const onBookmark = async (messageId: string, on: boolean) => {
    if (!threadId) return;
    await mark({ workspaceId: workspace.id, threadId, messageId, on })
      .unwrap()
      .catch((e: unknown) => toast.error(errorMessage(e)));
  };
  // A failed question may be in the chat already.
  const last = messages.at(-1);
  const asked = chat.status === "failed" && last?.role === "user" && last.text === chat.question;

  const panelBody = <FilesPanel workspaceId={workspace.id} made={made} attached={attached} />;

  return (
    <div className="flex h-full">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b px-4">
          <div className="flex min-w-0 items-center gap-2">
            <h1 className="truncate text-sm font-medium">
              {threadId ? (thread.data?.title ?? "") : about ? "New chat about a project" : "New chat"}
            </h1>
            {about && !app && !preview && (
              <Link
                to={`/w/${workspace.id}/projects/${about.id}`}
                className="flex max-w-48 min-w-0 items-center gap-1 rounded-full border px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground"
                title={about.repo || about.name}
              >
                <FolderGit2 className="size-3" aria-hidden />
                <span className="truncate">{projectName(about.name)}</span>
              </Link>
            )}
            {withAgent && (
              <Link
                to={
                  manageAgents
                    ? `/w/${workspace.id}/agents`
                    : newChatPath(workspace.id, { agentId: withAgent.removed ? null : withAgent.id })
                }
                className="flex max-w-48 min-w-0 items-center gap-1 rounded-full border px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground"
                title={withAgent.removed ? "This agent was removed" : "This chat's agent"}
              >
                <Bot className="size-3 shrink-0" aria-hidden />
                <span className="truncate">{withAgent.name}</span>
                {withAgent.removed && <span className="shrink-0">(removed)</span>}
              </Link>
            )}
          </div>
          <div className="flex items-center gap-1">
            <span className="mr-1 hidden text-xs text-muted-foreground sm:inline">
              {left === null ? "No daily limit" : `${left}/${limit} left today`}
            </span>
            {threadId && (
              <Button
                variant="ghost"
                size="sm"
                aria-label="New chat"
                onClick={() =>
                  navigate(
                    newChatPath(workspace.id, {
                      projectId: about?.id,
                      agentId: withAgent?.removed ? null : withAgent?.id,
                    }),
                  )
                }
              >
                <Plus className="size-4" />
                <span className="hidden sm:inline">New chat</span>
              </Button>
            )}
            {inApp && manageAgents && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button asChild variant="ghost" size="icon">
                    <Link to={`/w/${workspace.id}/agents`} aria-label="AI agents">
                      <Bot className="size-4" />
                    </Link>
                  </Button>
                </TooltipTrigger>
                <TooltipContent>AI agents</TooltipContent>
              </Tooltip>
            )}
            {reader.available && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-pressed={readAloud}
                    aria-label="Read every answer aloud"
                    onClick={() => {
                      if (readAloud) reader.stop();
                      dispatch(readAloudToggled());
                    }}
                  >
                    {readAloud ? <Volume2 className="size-4" /> : <VolumeX className="size-4" />}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>
                  {readAloud ? "Answers are read aloud" : "Read every answer aloud"}
                </TooltipContent>
              </Tooltip>
            )}
            {threadId && thread.data && (
              <ChatOptions as={wide ? "bar" : "menu"} workspaceId={workspace.id} chat={thread.data} />
            )}
            <Button
              variant={panel.open ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={panel.open}
              onClick={() => dispatch(filesPanelToggled())}
            >
              <Files className="size-4" />
              Files
              {made.length > 0 && (
                <Badge
                  variant="secondary"
                  className="h-4.5 min-w-4.5 rounded-full px-1 text-[10px] tabular-nums"
                >
                  {made.length}
                </Badge>
              )}
            </Button>
          </div>
        </div>

        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl px-4 py-8">
            {empty && app?.welcome && view?.welcome ? (
              <WelcomeCard
                welcome={app.welcome}
                workspaceId={workspace.id}
                disabled={answering}
                onTopic={(question) => {
                  showWelcome(false);
                  ask(question, [], true);
                }}
                onClose={() => showWelcome(false)}
              />
            ) : empty ? (
              <div className="kohda-alive -mt-4 flex flex-col items-center text-center sm:mt-0">
                <span
                  className="grid size-12 place-items-center rounded-2xl bg-primary/10 text-[1.25rem] sm:size-16 sm:text-[1.6rem]"
                  aria-hidden
                >
                  <KohdaFace />
                </span>
                <h1 className="mt-3 text-2xl font-semibold tracking-tight">
                  {about
                    ? `Ask about ${projectName(about.name)}`
                    : withAgent
                      ? withAgent.name
                      : first
                        ? `Hi, ${first}`
                        : "Ask Kohda"}
                </h1>
                <p className="mt-1.5 text-sm text-muted-foreground">
                  {about
                    ? `Kohda answers from ${about.repo}'s code and what it learned at onboarding.`
                    : picked
                      ? picked.useFor
                      : "What can I help you with today?"}
                </p>
                {!withAgent && (
                  <PromptIdeas
                    className="mt-6 w-full text-left sm:mt-8"
                    ideas={ideas}
                    onPick={ask}
                    disabled={answering}
                  />
                )}
                {!withAgent && <ConnectApps workspaceId={workspace.id} className="mt-4 sm:mt-6" />}
                {app?.welcome && (
                  <Button variant="link" size="sm" className="mt-4" onClick={() => showWelcome(true)}>
                    New here? Get started with Kohda
                  </Button>
                )}
              </div>
            ) : (
              <div className="space-y-6">
                {messages.map((m, i) =>
                  isEmptyAnswer(m) ? null : (
                    <div
                      key={`${m.role}-${i}-${m.at}`}
                      id={m.role === "assistant" ? m.id : undefined}
                      className="scroll-mt-4"
                    >
                      <MessageView
                        message={m}
                        onEdit={withAgent?.removed ? undefined : edit}
                        onBookmark={onBookmark}
                        readKey={threadId ? messageKey(threadId, i) : undefined}
                        revealFrom={i === newest ? revealFrom : undefined}
                        onReply={ask}
                        busy={answering}
                        workspaceId={workspace.id}
                        onOpenFile={openFile}
                        chatFiles={known}
                        projectId={about?.id ?? thread.data?.codingProjectId ?? undefined}
                        codingTasks={cards.get(i)}
                        open={i === messages.length - 1 && !liveHere}
                      />
                    </div>
                  ),
                )}
                {liveHere && chat.question && !asked && (
                  <UserBubble
                    text={chat.question}
                    files={chat.questionFiles}
                    workspaceId={workspace.id}
                    onOpenFile={openFile}
                  />
                )}
                {liveHere && chat.status === "answering" && (
                  <AssistantAnswer text={chat.live.text} steps={chat.live.steps} live />
                )}
                {autoOnly && <p className="text-sm text-muted-foreground">Looking in the app…</p>}
                {!liveHere && !!pending.length && !autoOnly && (
                  <ConfirmCard
                    changes={pending}
                    busy={answering || cancelState.isLoading}
                    onConfirm={confirm}
                    onCancel={onCancel}
                  />
                )}
                {liveHere && chat.status === "failed" && (
                  <Alert variant="destructive">
                    <AlertCircle className="size-4" />
                    <AlertDescription className="flex items-center justify-between gap-3">
                      {chat.error}
                      <Button size="sm" variant="outline" onClick={() => dispatch(errorDismissed())}>
                        Dismiss
                      </Button>
                    </AlertDescription>
                  </Alert>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="mx-auto w-full max-w-3xl px-4 pb-4">
          {!threadId && !app && !preview && (
            <div className="flex flex-wrap gap-2">
              <ProjectPicker workspaceId={workspace.id} disabled={answering} />
              <AgentPicker workspaceId={workspace.id} disabled={answering} />
            </div>
          )}
          <Composer
            workspaceId={workspace.id}
            onSend={ask}
            onVoice={voice}
            disabled={answering || !!withAgent?.removed}
            onStop={answering ? () => void dispatch(stopAnswer({ workspaceId: workspace.id })) : undefined}
            stopping={chat.stopping}
            autoFocus
            tools={
              inApp && (
                <AgentPicker
                  workspaceId={workspace.id}
                  disabled={answering}
                  small
                  chat={threadId ? { agent: withAgent } : undefined}
                />
              )
            }
          />
          <p className="mt-2 flex items-center justify-center gap-1.5 text-xs text-muted-foreground">
            <ShieldCheck className="size-3.5" aria-hidden />
            You confirm changes before they're made. Kohda can make mistakes.
          </p>
        </div>
      </div>

      {wide ? (
        panel.open && (
          <aside className="w-96 shrink-0 border-l xl:w-[26rem]" aria-label="Files">
            {panelBody}
          </aside>
        )
      ) : (
        <Sheet open={panel.open} onOpenChange={(v) => dispatch(filesPanelToggled(v))}>
          <SheetContent side="right" showCloseButton={false} className="w-full gap-0 p-0 sm:max-w-md">
            <SheetTitle className="sr-only">Files</SheetTitle>
            {panelBody}
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}
