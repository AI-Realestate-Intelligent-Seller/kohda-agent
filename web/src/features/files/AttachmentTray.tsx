import { AlertCircle, Loader2, X } from "lucide-react";

import { FileIcon } from "@/features/files/FileIcon";
import { formatBytes } from "@/features/files/filesApi";
import type { PendingFile } from "@/features/files/useAttachments";
import { cn } from "@/lib/utils";

type Props = { files: PendingFile[]; onRemove: (key: string) => void; className?: string };

/** The files picked for the next question, each uploading, ready, or failed. */
export function AttachmentTray({ files, onRemove, className }: Props) {
  if (!files.length) return null;
  return (
    <ul className={cn("flex flex-wrap gap-2", className)} aria-label="Attached files">
      {files.map((f) => (
        <li
          key={f.key}
          className={cn(
            "relative flex max-w-56 items-center gap-2 overflow-hidden rounded-lg border bg-muted/60 py-1.5 pr-7 pl-1.5 text-xs",
            f.status === "failed" && "border-destructive/40 bg-destructive/5",
          )}
          title={f.error ?? f.name}
        >
          {f.preview ? (
            <img src={f.preview} alt="" className="size-8 shrink-0 rounded object-cover" />
          ) : (
            <span className="flex size-8 shrink-0 items-center justify-center rounded bg-background">
              <FileIcon mimeType={f.mimeType} name={f.name} className="text-muted-foreground" />
            </span>
          )}
          <span className="min-w-0">
            <span className="block truncate font-medium">{f.name}</span>
            <span className="flex items-center gap-1 text-muted-foreground">
              {f.status === "uploading" && <Loader2 className="size-3 animate-spin" aria-hidden />}
              {f.status === "failed" && <AlertCircle className="size-3 text-destructive" aria-hidden />}
              {f.status === "failed" ? (
                <span className="truncate text-destructive">{f.error}</span>
              ) : f.status === "uploading" ? (
                `${Math.round(f.progress * 100)}%`
              ) : (
                formatBytes(f.size)
              )}
            </span>
          </span>
          <button
            type="button"
            onClick={() => onRemove(f.key)}
            aria-label={`Remove ${f.name}`}
            className="absolute top-1 right-1 rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground"
          >
            <X className="size-3.5" />
          </button>
          {f.status === "uploading" && (
            <span
              className="absolute bottom-0 left-0 h-0.5 bg-primary transition-[width]"
              style={{ width: `${f.progress * 100}%` }}
              aria-hidden
            />
          )}
        </li>
      ))}
    </ul>
  );
}
