import { Bookmark, Check, Copy, Download, Loader2, Pencil, Square, Volume2, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

import type { FileRef, Message, UserMessage } from "@/api/types";
import { KohdaFace, type KohdaExpression } from "@/components/kohda/KohdaFace";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { answersText } from "@/features/chat/answers";
import { copyText } from "@/features/chat/copy";
import { fileOf, type FileLinks, type LinkedFile } from "@/features/chat/links";
import { Markdown } from "@/features/chat/Markdown";
import { MessageButtons } from "@/features/chat/MessageButtons";
import { QuestionsForm } from "@/features/chat/QuestionsForm";
import { clearHandOff, noteLive, useTypewriter } from "@/features/chat/typewriter";
import { FileCard } from "@/features/files/FileCard";
import { FileIcon } from "@/features/files/FileIcon";
import { DownloadButton, FileImage } from "@/features/files/fileContent";
import { isImage } from "@/features/files/filesApi";
import { AppCodingCard } from "@/features/coding/AppCodingCard";
import { CodingCard } from "@/features/coding/CodingCard";
import { useReader } from "@/features/voice/reader";
import { cn } from "@/lib/utils";

const withId = (f: FileRef): f is FileRef & { id: string } => !!f.id;

/** Opens a file in the side panel. */
export type OpenFile = (id: string) => void;

const ACTION =
  "inline-flex items-center gap-1.5 rounded-md px-1.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary disabled:pointer-events-none disabled:opacity-50";

function Action({ label, children, ...props }: React.ComponentProps<"button"> & { label: string }) {
  return (
    <button type="button" className={ACTION} aria-label={label} title={label} {...props}>
      {children}
    </button>
  );
}

type BubbleProps = {
  text: string;
  files?: FileRef[];
  workspaceId: string;
  onOpenFile: OpenFile;
  /** A sent message that can be changed and sent again. */
  onEdit?: (text: string) => void;
  /** Sent already: its Copy (and Edit) are under it. */
  sent?: boolean;
  busy?: boolean;
};

/** The sent message as a box, to change it and send it again. */
function EditBox({
  text,
  onSend,
  onClose,
}: {
  text: string;
  onSend: (text: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(text);
  const ready = !!value.trim();
  const send = () => {
    if (!ready) return;
    onClose();
    onSend(value.trim());
  };
  return (
    <div className="w-full max-w-[85%] rounded-2xl border bg-card p-3">
      <Textarea
        autoFocus
        dir="auto"
        aria-label="Edit your message"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
        className="max-h-[50dvh] resize-none"
      />
      <p className="mt-2 text-xs text-muted-foreground">
        Everything after this message is replaced. Changes Kohda already made stay made.
      </p>
      <div className="mt-2 flex justify-end gap-2">
        <Button variant="ghost" size="sm" onClick={onClose}>
          Cancel
        </Button>
        <Button size="sm" onClick={send} disabled={!ready}>
          Send
        </Button>
      </div>
    </div>
  );
}

export function UserBubble({ text, files = [], workspaceId, onOpenFile, onEdit, sent, busy }: BubbleProps) {
  const [editing, setEditing] = useState(false);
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
      {editing && onEdit ? (
        <EditBox text={text} onSend={onEdit} onClose={() => setEditing(false)} />
      ) : (
        <div
          dir="auto"
          className="max-w-[85%] rounded-2xl rounded-br-md bg-secondary px-4 py-2.5 text-[0.95rem] leading-relaxed whitespace-pre-wrap text-secondary-foreground"
        >
          {text}
        </div>
      )}
      {sent && !editing && (
        <div className="flex gap-1">
          {onEdit && (
            <Action label="Edit message" disabled={busy} onClick={() => setEditing(true)}>
              <Pencil className="size-3.5" aria-hidden />
            </Action>
          )}
          <Action label="Copy message" onClick={() => void copyText(text)}>
            <Copy className="size-3.5" aria-hidden />
          </Action>
        </div>
      )}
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
  /** Under a finished answer, beside Read aloud: Copy, Bookmark. */
  actions?: ReactNode;
  children?: ReactNode;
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
      className={ACTION}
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
  actions,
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
        {!live && !typing && (
          <div className="mt-2 flex flex-wrap gap-1 empty:hidden">
            {actions}
            {readKey && <ReadAloudButton readKey={readKey} text={full} />}
          </div>
        )}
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
  onEdit?: (message: UserMessage, text: string) => void;
  onBookmark?: (id: string, on: boolean) => void;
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
  onEdit,
  onBookmark,
}: Props) {
  if (message.role === "user")
    return (
      <UserBubble
        text={message.text}
        files={message.files}
        workspaceId={workspaceId}
        onOpenFile={onOpenFile}
        onEdit={onEdit && message.id ? (text) => onEdit(message, text) : undefined}
        sent
        busy={busy}
      />
    );
  const { id, bookmarked } = message;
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
      actions={
        <>
          {!!message.text.trim() && (
            <Action label="Copy response" onClick={() => void copyText(message.text)}>
              <Copy className="size-3.5" aria-hidden />
            </Action>
          )}
          {id && onBookmark && (
            <Action
              label={bookmarked ? "Remove bookmark" : "Bookmark response"}
              aria-pressed={!!bookmarked}
              onClick={() => onBookmark(id, !bookmarked)}
            >
              <Bookmark className={cn("size-3.5", bookmarked && "fill-primary text-primary")} aria-hidden />
            </Action>
          )}
        </>
      }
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
      {message.coding?.map((work) => (
        <AppCodingCard
          key={work.kind === "plan" ? work.session + work.file : work.id}
          work={work}
          onReply={onReply}
          busy={busy}
        />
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
