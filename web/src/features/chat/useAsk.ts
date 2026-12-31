import { useNavigate } from "react-router";

import { useAppDispatch, useAppSelector } from "@/app/hooks";
import type { Attachment, Thread, UserMessage } from "@/api/types";
import { askQuestion, selectAnswering } from "@/features/chat/chatSlice";
import { handOff } from "@/features/chat/typewriter";
import { readAloudToggled, selectReadAloud, selectVoice, voiceOpened } from "@/features/settings/uiSlice";
import { messageKey, useReader } from "@/features/voice/reader";

/** The newest answer in a thread, with its reader key: what "read every answer aloud" reads. */
export function lastAnswer(thread: Thread): { key: string; text: string } | null {
  const i = thread.messages.findLastIndex((m) => m.role === "assistant");
  const m = thread.messages[i];
  return m && m.text.trim() ? { key: messageKey(thread.id, i), text: m.text } : null;
}

/** A new chat's address: plain, about a project, or with an agent. */
export function newChatPath(
  workspaceId: string,
  about: { projectId?: string | null; agentId?: string | null } = {},
) {
  const query = about.projectId
    ? `?project=${encodeURIComponent(about.projectId)}`
    : about.agentId
      ? `?agent=${encodeURIComponent(about.agentId)}`
      : "";
  return `/w/${workspaceId}/chat${query}`;
}

/**
 * ask(text, attachments?) sends a question in this workspace, in an existing chat or a new one (about projectId, or with
 * agentId, when given). A new chat opens /chat
 * while the answer is written; once Kohda has saved it, ChatPage moves to /chat/:id (chatSlice.opened). With "read
 * every answer aloud" on (the speaker in the chat header), the answer is read out, like the Hub.
 */
export function useAsk(
  workspaceId: string,
  threadId: string | null,
  projectId: string | null = null,
  agentId: string | null = null,
) {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const answering = useAppSelector(selectAnswering);
  const readAloud = useAppSelector(selectReadAloud);
  const voiceOpen = useAppSelector(selectVoice).open;
  const reader = useReader();

  /** Reads a finished answer when the person wants every answer read (voice mode reads its own). */
  const readIfWanted = (thread: Thread, aloud = readAloud) => {
    const answer = lastAnswer(thread);
    if (answer && aloud && reader.available && !voiceOpen) reader.read(answer.key, answer.text);
  };

  /** `aloud`: read this answer out whatever the speaker was set to (and turn it on, so the chat goes on by voice). */
  const ask = (text: string, attachments: Attachment[] = [], aloud = false, editId?: string) => {
    if (aloud) dispatch(readAloudToggled(true));
    if (!threadId) navigate(newChatPath(workspaceId, { projectId, agentId }));
    reader.stop();
    void dispatch(askQuestion({ workspaceId, threadId, text, attachments, projectId, agentId, editId })).then(
      (done) => {
        if (askQuestion.fulfilled.match(done)) {
          handOff(done.payload.id); // the saved answer types on from where the live one was
          readIfWanted(done.payload, aloud || undefined);
        }
      },
    );
  };
  /** Sends a changed message in place of a sent one: that one and everything after it leave the chat. */
  const edit = (message: UserMessage, text: string) => {
    const files = (message.files ?? []).flatMap((f) => (f.id ? [{ ...f, id: f.id }] : []));
    if (message.id) ask(text, files, false, message.id);
  };
  /** Opens voice mode in this chat (the composer shows the button only where there's a working mic). */
  const voice = () => {
    reader.stop();
    dispatch(voiceOpened(threadId));
  };
  return { ask, edit, voice, answering, readIfWanted };
}
