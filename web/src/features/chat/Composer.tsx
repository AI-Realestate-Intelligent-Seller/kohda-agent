import { ArrowUp, AudioLines, HardDrive, Loader2, Mic, Paperclip, Square } from "lucide-react";
import {
  type ClipboardEvent,
  type DragEvent,
  type KeyboardEvent,
  type ReactNode,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";

import type { Attachment } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import "@/components/kohda/kohda.css";
import { AttachmentTray } from "@/features/files/AttachmentTray";
import { ACCEPT } from "@/features/files/filesApi";
import { useAttachments } from "@/features/files/useAttachments";
import { LanguagePicker } from "@/features/voice/LanguagePicker";
import { useVoiceInput } from "@/hooks/useVoiceInput";
import { appTakesFiles, panelView, watchPanel } from "@/lib/panel";
import { cn } from "@/lib/utils";

type Props = {
  workspaceId: string;
  onSend: (text: string, attachments: Attachment[]) => void;
  /** Opens hands-free voice chat. Leave out to hide the button. */
  onVoice?: () => void;
  disabled?: boolean;
  /** While Kohda answers: a Stop button takes the place of Send. */
  onStop?: () => void;
  stopping?: boolean;
  placeholder?: string;
  autoFocus?: boolean;
  className?: string;
  /** More in the row under the text: the agent picker. */
  tools?: ReactNode;
};

/** Kohda's limit on one question (api/schemas.py AskBody). */
export const MAX_QUESTION = 4000;
const FILES_ONLY = "Please take a look at the attached files.";

function IconButton({ label, children, ...props }: React.ComponentProps<typeof Button> & { label: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={label}
          className="size-9 rounded-xl"
          {...props}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

/**
 * The question box. Enter sends, Shift+Enter makes a new line. Files come by the paperclip, drag and drop, or paste,
 * and upload straight away; the mic types what you say; the wave button opens voice chat.
 */
export function Composer({
  workspaceId,
  onSend,
  onVoice,
  disabled,
  onStop,
  stopping,
  placeholder,
  autoFocus,
  className,
  tools,
}: Props) {
  const [text, setText] = useState("");
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const files = useAttachments(workspaceId);
  const appPick = useSyncExternalStore(watchPanel, panelView)?.pick; // the app's own picker, in its chat panel
  // The mic: Gemini writes out what you said when you press stop (or the browser's speech, phrase by phrase).
  const dictation = useVoiceInput({
    workspaceId,
    onText: (said) => {
      if (said) setText((t) => `${t}${t && !/\s$/.test(t) ? " " : ""}${said}`.slice(0, MAX_QUESTION));
      box.current?.focus();
    },
  });
  const listening = dictation.state === "recording";
  const writing = dictation.state === "transcribing";
  const hasText = text.trim().length > 0;
  const ready = (hasText || files.hasReady) && !files.uploading && !listening && !writing && !disabled;

  const send = () => {
    if (!ready) return;
    if (listening) dictation.cancel();
    onSend(hasText ? text.trim() : FILES_ONLY, files.take());
    setText("");
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };
  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = Array.from(e.clipboardData.files);
    if (!pasted.length) return;
    e.preventDefault();
    files.add(pasted);
  };
  const onDrop = (e: DragEvent<HTMLFormElement>) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length) files.add(e.dataTransfer.files);
  };
  const shown = listening && dictation.interim ? `${text}${text ? " " : ""}${dictation.interim}` : text;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={onDrop}
      className={cn(
        "relative rounded-2xl border bg-card shadow-sm transition-shadow focus-within:ring-2 focus-within:ring-ring/40",
        dragging && "ring-2 ring-primary/50",
        className,
      )}
    >
      {dragging && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded-2xl bg-primary/5 text-sm font-medium text-primary">
          Drop files to attach
        </div>
      )}
      <AttachmentTray files={files.files} onRemove={files.remove} className="px-3 pt-3" />
      <label htmlFor="composer" className="sr-only">
        Your message
      </label>
      <Textarea
        id="composer"
        ref={box}
        value={shown}
        onChange={(e) => setText(e.target.value.slice(0, MAX_QUESTION))}
        onKeyDown={onKeyDown}
        onPaste={onPaste}
        placeholder={
          writing
            ? "Writing out what you said…"
            : listening
              ? "Listening… press stop when you're done"
              : (placeholder ??
                (dictation.supported ? "Type to Kohda, or tap voice to talk…" : "Ask Kohda anything…"))
        }
        autoFocus={autoFocus}
        readOnly={listening || writing}
        dir="auto"
        rows={1}
        className="max-h-60 min-h-14 resize-none border-0 bg-transparent px-4 pt-4 pb-1 text-[0.95rem] shadow-none focus-visible:ring-0 dark:bg-transparent"
      />
      {dictation.error && <p className="px-4 text-xs text-destructive">{dictation.error}</p>}
      <div className="flex items-center gap-1 px-2 pb-2">
        <input
          ref={picker}
          type="file"
          accept={appTakesFiles() ? undefined : ACCEPT} // an app that takes files takes any kind
          multiple
          hidden
          onChange={(e) => {
            if (e.target.files) files.add(e.target.files);
            e.target.value = "";
          }}
        />
        <IconButton label="Attach files" onClick={() => picker.current?.click()} disabled={disabled}>
          <Paperclip className="size-4" />
        </IconButton>
        {appPick && appTakesFiles() && (
          <IconButton label={appPick} onClick={() => void files.pick()} disabled={disabled}>
            <HardDrive className="size-4" />
          </IconButton>
        )}
        {dictation.supported && (
          <IconButton
            label={writing ? "Writing it out" : listening ? "Stop and write it out" : "Dictate"}
            onClick={() => (listening ? dictation.stop() : dictation.start())}
            disabled={writing || disabled}
            className={cn(
              "relative size-9 rounded-xl",
              listening && "bg-destructive/10 text-destructive hover:bg-destructive/15",
            )}
            aria-pressed={listening}
          >
            {writing ? (
              <Loader2 className="size-4 animate-spin" />
            ) : listening ? (
              <Square className="size-3.5 fill-current" />
            ) : (
              <Mic className="size-4" />
            )}
          </IconButton>
        )}
        {dictation.supported && <LanguagePicker disabled={listening || writing || disabled} />}
        {tools}
        {listening && dictation.mode === "gemini" && (
          <span
            className="kohda-voice-waveform"
            style={{ "--kohda-voice-level": dictation.level } as React.CSSProperties}
            aria-hidden
          >
            <span />
            <span />
            <span />
            <span />
            <span />
          </span>
        )}
        <span className="ml-auto pr-1 text-xs text-muted-foreground tabular-nums">
          {text.length > MAX_QUESTION - 400 ? `${text.length}/${MAX_QUESTION}` : ""}
        </span>
        {onVoice && dictation.supported && (
          <IconButton label="Voice chat" onClick={onVoice} disabled={disabled}>
            <AudioLines className="size-4" />
          </IconButton>
        )}
        {onStop ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={onStop}
            disabled={stopping}
            className="h-9 rounded-xl"
          >
            {stopping ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden />
            ) : (
              <Square className="size-3 fill-current" aria-hidden />
            )}
            {stopping ? "Stopping…" : "Stop"}
          </Button>
        ) : (
          <Button type="submit" size="icon" disabled={!ready} aria-label="Send" className="size-9 rounded-xl">
            <ArrowUp className="size-4" />
          </Button>
        )}
      </div>
    </form>
  );
}
