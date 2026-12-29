import { Check, Download, Loader2, Square, Volume2, X } from "lucide-react";
import { useEffect } from "react";

import type { FileRef, Message } from "@/api/types";
import { KohdaFace, type KohdaExpression } from "@/components/kohda/KohdaFace";
import { answersText } from "@/features/chat/answers";
import { fileOf, type FileLinks, type LinkedFile } from "@/features/chat/links";
import { Markdown } from "@/features/chat/Markdown";
import { MessageButtons } from "@/features/chat/MessageButtons";
import { QuestionsForm } from "@/features/chat/QuestionsForm";
import { clearHandOff, noteLive, useTypewriter } from "@/features/chat/typewriter";
import { FileCard } from "@/features/files/FileCard";
import { FileIcon } from "@/features/files/FileIcon";
import { DownloadButton, FileImage } from "@/features/files/fileContent";
import { isImage } from "@/features/files/filesApi";
import { CodingCard } from "@/features/coding/CodingCard";
import { useReader } from "@/features/voice/reader";

const withId = (f: FileRef): f is FileRef & { id: string } => !!f.id;

/** Opens a file in the side panel. */
export type OpenFile = (id: string) => void;

type BubbleProps = { text: string; files?: FileRef[]; workspaceId: string; onOpenFile: OpenFile };

export function UserBubble({ text, files = [], workspaceId, onOpenFile }: BubbleProps) {
  return (
    <div className="flex flex-col items-end gap-1.5">
      {!!files.length && (
        <ul className="flex max-w-[85%] flex-wrap justify-end gap-1.5" aria-label="Attached files">
          {files.map((f, i) => (
            <li key={f.id ?? `${f.name}-${i}`}>
              <button
                type="button"
                disabled={!f.id}
                onClick={() => f.id && onOpenFile(f.id)}
                className="flex max-w-52 items-center gap-2 rounded-lg border bg-card p-1 pr-2.5 text-xs transition-colors hover:border-primary/40"
              >
                {f.id && isImage(f.mimeType) ? (
                  <FileImage
                    workspaceId={workspaceId}
                    fileId={f.id}
                    alt=""
                    loading="lazy"
                    className="size-7 rounded object-cover"
                  />
                ) : (
                  <span className="flex size-7 items-center justify-center rounded bg-muted">
                    <FileIcon
                      mimeType={f.mimeType}
                      name={f.name}
                      className="size-3.5 text-muted-foreground"
                    />
                  </span>
                )}
                <span className="truncate">{f.name}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div
        dir="auto"
        className="max-w-[85%] rounded-2xl rounded-br-md bg-secondary px-4 py-2.5 text-[0.95rem] leading-relaxed whitespace-pre-wrap text-secondary-foreground"
      >
        {text}
      </div>
    </div>
  );
}

/** A finished step's tick. Changes come with their own mark ("✓ …", "✗ … (failed)"), so it isn't shown twice. */
const StepMark = ({ step }: { step: string }) =>
  step.startsWith("✗ ") ? (
    <X className="size-3 shrink-0 text-destructive" aria-hidden />
  ) : (
    <Check className="size-3 shrink-0" aria-hidden />
  );
const stepText = (step: string) => step.replace(/^[✓✗] /, "");

function Steps({ steps, live }: { steps: string[]; live?: boolean }) {
  if (!steps.length) return null;
  return (
    <ul className="mb-2 space-y-1 text-xs text-muted-foreground">
      {steps.map((s, i) => (
        <li key={`${s}-${i}`} className="flex items-center gap-1.5">
          {live && i === steps.length - 1 ? (
            <Loader2 className="size-3 animate-spin" aria-hidden />
          ) : (
            <StepMark step={s} />
          )}
          {stepText(s)}
        </li>
      ))}
    </ul>
  );
}

type AnswerProps = {
  text: string;
  steps: string[];
  live?: boolean;
  /** Finished answers: the reader's key, for Read aloud. */
  readKey?: string;
  /** A just-finished answer: type on from here (the live block's place). Undefined: show it all. */
  revealFrom?: number;
  links?: FileLinks;
  children?: React.ReactNode;
};

/** Kohda's face beside an answer, like the Hub: talking while it's read aloud, busy while it works. */
export function ReplyIcon({ expression = "idle" }: { expression?: KohdaExpression }) {
  return (
    <span
      className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-full bg-primary/10 text-[0.85rem]"
      aria-hidden
    >
      <KohdaFace expression={expression} />
    </span>
  );
}

function ReadAloudButton({ readKey, text }: { readKey: string; text: string }) {
  const reader = useReader();
  if (!reader.available || !text.trim()) return null;
  const mine = reader.speakingKey === readKey;
  return (
    <button
      type="button"
      onClick={() => (mine ? reader.stop() : reader.read(readKey, text))}
      className="mt-2 inline-flex items-center gap-1.5 rounded-md px-1.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary"
    >
      {mine && reader.loading ? (
        <Loader2 className="size-3 animate-spin" />
      ) : mine ? (
        <Square className="size-3 fill-current" />
      ) : (
        <Volume2 className="size-3" />
      )}
      {mine ? (reader.loading ? "Getting the voice ready…" : "Stop") : "Read aloud"}
    </button>
  );
}

export function AssistantAnswer({
  text: full,
  steps,
  live,
  readKey,
  revealFrom,
  links,
  children,
}: AnswerProps) {
  const reader = useReader();
  const speaking = !!readKey && reader.speakingKey === readKey;
  const text = useTypewriter(full, live ? 0 : revealFrom);
  const typing = text.length < full.length;
  useEffect(() => {
    if (live) noteLive(text.length);
  }, [live, text.length]);
  useEffect(() => {
    if (revealFrom !== undefined) clearHandOff(); // taken: coming back to this chat later shows it whole
  }, [revealFrom]);
  if (live && !text)
    return (
      <div className="flex gap-3">
        <ReplyIcon expression="working" />
        <div className="min-w-0 flex-1 rounded-2xl rounded-tl-md border bg-card px-4 py-3 text-sm shadow-xs">
          <p className="flex items-center gap-2 font-semibold text-primary">
            <Loader2 className="size-4 animate-spin" aria-hidden />
            Working on your request…
          </p>
          {!!steps.length && (
            <ul className="mt-2 space-y-1 text-xs text-muted-foreground" aria-label="Activity">
              {steps.map((s, i) => (
                <li key={`${s}-${i}`} className="flex items-center gap-1.5">
                  {i === steps.length - 1 ? (
                    <span className="size-1.5 animate-pulse rounded-full bg-primary" aria-hidden />
                  ) : (
                    <StepMark step={s} />
                  )}
                  {stepText(s)}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    );
  return (
    <div className="flex gap-3">
      <ReplyIcon expression={speaking ? "speaking" : live ? "working" : "idle"} />
      <div className="min-w-0 flex-1">
        <div
          className="rounded-2xl rounded-tl-md border bg-card px-4 py-3 text-[0.95rem] shadow-xs"
          dir="auto"
        >
          <Steps steps={steps} live={live && !text} />
          <Markdown text={text} links={links} />
          {!typing && children}
        </div>
        {readKey && !live && !typing && <ReadAloudButton readKey={readKey} text={full} />}
      </div>
    </div>
  );
}

type Props = {
  message: Message;
  readKey?: string;
  revealFrom?: number;
  onReply: (text: string) => void;
  busy: boolean;
  workspaceId: string;
  onOpenFile: OpenFile;
  /** Every file in this chat: a link Kohda writes to one of them opens it here. */
  chatFiles?: LinkedFile[];
  /** The chat's project and the tasks whose live card belongs under this answer. */
  projectId?: string;
  codingTasks?: number[];
  /** The newest answer, with nothing going on: its questions can still be answered. */
  open?: boolean;
};

export function MessageView({
  message,
  readKey,
  revealFrom,
  onReply,
  busy,
  workspaceId,
  onOpenFile,
  chatFiles = [],
  projectId,
  codingTasks = [],
  open,
}: Props) {
  if (message.role === "user")
    return (
      <UserBubble
        text={message.text}
        files={message.files}
        workspaceId={workspaceId}
        onOpenFile={onOpenFile}
      />
    );
  const images = (message.images ?? []).filter(withId);
  const files = (message.files ?? []).filter(withId);
  const here = [...images, ...files];
  const links: FileLinks = {
    find: (href, label) => fileOf(href, label, here, chatFiles),
    open: onOpenFile,
  };
  return (
    <AssistantAnswer
      text={message.text}
      steps={message.steps}
      readKey={readKey}
      revealFrom={revealFrom}
      links={links}
    >
      {!!images.length && (
        <div className="mt-3 flex flex-wrap gap-2">
          {images.map((f) => (
            <figure key={f.id} className="max-w-full overflow-hidden rounded-xl border">
              <button
                type="button"
                onClick={() => onOpenFile(f.id)}
                className="block max-w-full focus-visible:ring-2 focus-visible:ring-primary/40"
                aria-label={`Open ${f.name}`}
              >
                <FileImage
                  workspaceId={workspaceId}
                  fileId={f.id}
                  alt={f.name}
                  loading="lazy"
                  className="max-h-72 max-w-full object-contain"
                />
              </button>
              <figcaption className="flex items-center gap-2 border-t py-0.5 pr-0.5 pl-3 text-xs text-muted-foreground">
                <span className="w-0 min-w-0 flex-1 truncate">{f.name}</span>
                <DownloadButton
                  workspaceId={workspaceId}
                  file={f}
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Download ${f.name}`}
                >
                  <Download className="size-4" />
                </DownloadButton>
              </figcaption>
            </figure>
          ))}
        </div>
      )}
      {!!files.length && (
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {files.map((f) => (
            <FileCard
              key={f.id}
              workspaceId={workspaceId}
              file={{ id: f.id, name: f.name, mimeType: f.mimeType, source: "kohda" }}
              onOpen={onOpenFile}
            />
          ))}
        </div>
      )}
      {!!message.sources?.length && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {message.sources.map((s) => (
            <a
              key={s.url}
              href={s.url}
              target="_blank"
              rel="noreferrer noopener"
              className="max-w-64 truncate rounded-full bg-muted px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
            >
              {s.title}
            </a>
          ))}
        </div>
      )}
      {projectId &&
        codingTasks.map((n) => (
          <CodingCard key={n} workspaceId={workspaceId} projectId={projectId} number={n} />
        ))}
      {!!message.buttons?.length && (
        <MessageButtons buttons={message.buttons} onReply={onReply} disabled={busy} links={links} />
      )}
      {open && message.ask && (
        <QuestionsForm
          questions={message.ask.questions}
          busy={busy}
          onSend={(answers) => onReply(answersText(message.ask!.questions, answers))}
          skip={
            message.ask.skip
              ? { label: message.ask.skip, onSkip: () => onReply(message.ask!.skip!) }
              : undefined
          }
        />
      )}
    </AssistantAnswer>
  );
}
