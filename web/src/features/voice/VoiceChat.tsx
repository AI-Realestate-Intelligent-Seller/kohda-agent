import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";

import { useAppDispatch, useAppSelector } from "@/app/hooks";
import { errorMessage } from "@/api/errors";
import type { Thread } from "@/api/types";
import type { KohdaAvatarState } from "@/components/kohda/KohdaAvatar";
import { useMeQuery } from "@/features/auth/authApi";
import { useCancelChangeMutation, useChatStatusQuery, useThreadQuery } from "@/features/chat/chatApi";
import { askQuestion, confirmChange, selectChat } from "@/features/chat/chatSlice";
import { ConfirmCard } from "@/features/chat/ConfirmCard";
import { lastAnswer, newChatPath } from "@/features/chat/useAsk";
import { selectVoice, voiceClosed } from "@/features/settings/uiSlice";
import { useReader } from "@/features/voice/reader";
import { VoiceScreen } from "@/features/voice/VoiceScreen";
import { useVoiceInput } from "@/hooks/useVoiceInput";
import { spokenDecision } from "@/lib/spokenDecision";

/** listening → (Gemini writes it out) → thinking → speaking → listening, until paused or ended. */
type Phase = "listening" | "thinking" | "speaking" | "paused";

/** Once per browser session: the spoken hello (the Hub's INTRO_KEY). */
const HELLO_KEY = "kohda.voice-hello";
/** Voice mode pauses after this many turns in a row with nothing said (no paying to write out silence). */
const EMPTY_TURNS = 3;

/**
 * Voice mode, like a call with Kohda (the Hub's voice screen): only Kohda's figure, what it's doing, and call
 * controls. You talk, it sends when you pause, answers aloud in the Hub's voice, then listens again. "Yes" or
 * "cancel" answers a Confirm card. The words stay in the chat behind it ("Go to chat").
 */
function VoiceMode({ workspaceId, threadId }: { workspaceId: string; threadId: string | null }) {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const projectId = search.get("project");
  const agentId = search.get("agent");
  const chat = useAppSelector(selectChat);
  const reader = useReader();
  const { data: me } = useMeQuery();
  const { data: status } = useChatStatusQuery({ workspaceId });
  const [tid, setTid] = useState(threadId);
  const thread = useThreadQuery({ workspaceId, threadId: tid ?? "" }, { skip: !tid });
  const [cancelChange] = useCancelChangeMutation();
  const [phase, setPhase] = useState<Phase>("paused");
  const [note, setNote] = useState<string | null>(null);
  const phaseRef = useRef<Phase>("paused");
  const tidRef = useRef(threadId);
  const live = useRef(true);
  const empty = useRef(0);

  const go = (p: Phase) => {
    phaseRef.current = p;
    setPhase(p);
  };
  const pending = thread.data?.pending ?? [];
  const limit = status?.dailyLimit ?? 0;
  const outOfQuestions = limit > 0 && (status?.usedToday ?? 0) >= limit;

  const ear = useVoiceInput({
    workspaceId,
    utterance: true,
    onText: (text) => {
      if (!live.current || phaseRef.current !== "listening") return;
      if (!text) {
        // Nothing said: listen again, and pause after a few quiet turns.
        if (++empty.current >= EMPTY_TURNS) {
          empty.current = 0;
          go("paused");
        } else listen();
        return;
      }
      empty.current = 0;
      const choice = pendingRef.current.length ? spokenDecision(text) : null;
      if (choice) void decide(choice);
      else void send(text);
    },
  });
  const pendingRef = useRef(pending);
  useEffect(() => {
    pendingRef.current = pending;
  });

  function listen() {
    if (!live.current) return;
    if (outOfQuestions) {
      setNote("You've used today's questions. Voice is back tomorrow.");
      go("paused");
      return;
    }
    setNote(null);
    go("listening");
    ear.start();
  }

  /** Reads Kohda's answer in the Hub's voice, then listens again. */
  function answer(t: Thread) {
    tidRef.current = t.id;
    setTid(t.id);
    const said = lastAnswer(t);
    go("speaking");
    const next = () => {
      if (live.current && phaseRef.current === "speaking") listen();
    };
    if (said) reader.read(said.key, said.text, next);
    else next();
  }

  async function send(text: string) {
    go("thinking");
    if (!tidRef.current) navigate(newChatPath(workspaceId, { projectId, agentId }));
    const done = await dispatch(
      askQuestion({ workspaceId, threadId: tidRef.current, projectId, agentId, text }),
    );
    if (!live.current) return;
    if (askQuestion.rejected.match(done)) {
      toast.error(done.payload ?? "Kohda couldn't answer. Try again.");
      go("paused");
      return;
    }
    answer(done.payload);
  }

  /** "Yes" / "cancel" said while a change waits for an OK. */
  async function decide(choice: "confirm" | "cancel") {
    const id = tidRef.current;
    if (!id) return;
    go("thinking");
    if (choice === "confirm") {
      const done = await dispatch(confirmChange({ workspaceId, threadId: id }));
      if (!live.current) return;
      if (confirmChange.rejected.match(done)) {
        toast.error(done.payload ?? "Couldn't make the change.");
        go("paused");
        return;
      }
      answer(done.payload);
      return;
    }
    try {
      await cancelChange({ workspaceId, threadId: id }).unwrap();
      if (!live.current) return;
      go("speaking");
      reader.read("voice:cancelled", "Okay, I won't make that change.", () => {
        if (live.current && phaseRef.current === "speaking") listen();
      });
    } catch (e) {
      toast.error(errorMessage(e));
      go("paused");
    }
  }

  // Open: the hello the first time this session, then listen. Close: stop everything.
  const start = useRef(() => {});
  useEffect(() => {
    start.current = () => {
      reader.stop();
      if (sessionStorage.getItem(HELLO_KEY)) return listen();
      sessionStorage.setItem(HELLO_KEY, "1");
      const first = me?.user.name.trim().split(/\s+/)[0];
      go("speaking");
      reader.read(
        "voice:hello",
        `Hi${first ? ` ${first}` : ""}! I'm Kohda. Just talk to me, I'm listening.`,
        () => {
          if (live.current && phaseRef.current === "speaking") listen();
        },
      );
    };
  });
  const micReady = ear.supported;
  useEffect(() => {
    live.current = true;
    if (micReady) start.current();
    return () => {
      live.current = false;
    };
  }, [micReady]);

  const leave = (toChat: boolean) => {
    live.current = false;
    ear.cancel();
    reader.stop();
    dispatch(voiceClosed());
    if (toChat) navigate(`/w/${workspaceId}/chat${tidRef.current ? `/${tidRef.current}` : ""}`);
  };
  const leaveNow = useRef(leave);
  useEffect(() => {
    leaveNow.current = leave;
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && leaveNow.current(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const muted = phase === "paused";
  const toggleMute = () => {
    if (muted) {
      empty.current = 0;
      listen();
    } else {
      go("paused");
      ear.cancel();
      reader.stop();
    }
  };
  /** The figure: speaking → stop and listen; listening → send now; paused → listen. */
  const tapFigure = () => {
    if (phase === "speaking") {
      reader.stop();
      listen();
    } else if (phase === "listening" && ear.state === "recording") ear.stop();
    else if (phase === "paused") toggleMute();
  };

  const hearing = phase === "listening" && ear.state === "transcribing";
  const figure: KohdaAvatarState =
    phase === "speaking" && !reader.loading
      ? "speaking"
      : phase === "thinking" || hearing || (phase === "speaking" && reader.loading)
        ? "thinking"
        : phase === "listening"
          ? "listening"
          : "idle";
  const caption = !ear.supported
    ? "This browser can't use the microphone here."
    : (ear.error ?? note) ||
      (hearing
        ? "Got it…"
        : phase === "listening"
          ? ear.mode === "browser" && ear.interim
            ? "Listening… pause when you're done"
            : "Listening…"
          : phase === "thinking"
            ? (chat.live.steps.at(-1) ?? "Thinking…")
            : phase === "speaking"
              ? reader.loading
                ? "Getting the voice ready…"
                : "Tap Kohda to interrupt"
              : "Paused. Tap Kohda to talk.");
  const last = thread.data?.messages.at(-1);
  const extras =
    phase !== "thinking" &&
    last?.role === "assistant" &&
    (last.buttons?.length || last.images?.length || last.files?.length);
  const label =
    phase === "speaking"
      ? "Stop speaking"
      : phase === "listening"
        ? "Send what I said"
        : phase === "paused"
          ? "Start listening"
          : "Kohda";

  return (
    <VoiceScreen
      figure={figure}
      level={ear.level}
      caption={caption}
      label={label}
      muted={muted}
      busy={phase === "thinking" || hearing}
      supported={ear.supported}
      onFigure={tapFigure}
      onMute={toggleMute}
      onChat={() => leave(true)}
      onEnd={() => leave(false)}
      onLanguage={() => phase === "listening" && (ear.cancel(), listen())}
    >
      {extras ? (
        <p className="-mt-2 max-w-xs text-center text-sm text-muted-foreground">
          The answer has buttons or files. Tap Go to chat to see them.
        </p>
      ) : null}
      {!!pending.length && phase !== "thinking" && (
        <div className="w-full [&>section]:ml-0">
          <ConfirmCard
            changes={pending}
            busy={false}
            onConfirm={() => void decide("confirm")}
            onCancel={() => void decide("cancel")}
          />
          <p className="mt-2 text-center text-xs text-muted-foreground">Say "yes" to confirm or "cancel".</p>
        </div>
      )}
    </VoiceScreen>
  );
}

/** Mounted once in the app shell over the page, so a new chat moving to its own address doesn't end the call. */
export function VoiceChat({ workspaceId }: { workspaceId: string }) {
  const voice = useAppSelector(selectVoice);
  if (!voice.open) return null;
  return <VoiceMode key={voice.threadId ?? "new"} workspaceId={workspaceId} threadId={voice.threadId} />;
}
