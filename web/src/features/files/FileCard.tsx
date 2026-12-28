import { Download } from "lucide-react";

import { FileIcon } from "@/features/files/FileIcon";
import { fileKind } from "@/features/files/fileKinds";
import { DownloadButton, FileImage } from "@/features/files/fileContent";
import { formatBytes, isImage } from "@/features/files/filesApi";
import type { PanelFile } from "@/features/files/types";
import { cn } from "@/lib/utils";

type Props = {
  workspaceId: string;
  file: PanelFile;
  onOpen: (id: string) => void;
  active?: boolean;
  className?: string;
};

/** A file as a card: click opens it in the side panel; the arrow downloads it. */
export function FileCard({ workspaceId, file, onOpen, active, className }: Props) {
  const image = isImage(file.mimeType);
  return (
    <div
      className={cn(
        "group relative flex items-center gap-3 rounded-xl border bg-card p-2 pr-10 text-left transition-colors hover:border-primary/40",
        active && "border-primary/60 ring-2 ring-primary/20",
        className,
      )}
    >
      <button
        type="button"
        onClick={() => onOpen(file.id)}
        className="absolute inset-0 rounded-xl"
        aria-label={`Open ${file.name}`}
      />
      {image ? (
        <FileImage
          workspaceId={workspaceId}
          fileId={file.id}
          alt=""
          loading="lazy"
          className="size-10 shrink-0 rounded-md border object-cover"
        />
      ) : (
        <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-muted">
          <FileIcon mimeType={file.mimeType} name={file.name} className="size-5 text-muted-foreground" />
        </span>
      )}
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{file.name}</span>
        <span className="block text-xs text-muted-foreground">
          {fileKind(file.mimeType, file.name)}
          {file.size !== undefined && ` · ${formatBytes(file.size)}`}
        </span>
      </span>
      <DownloadButton
        workspaceId={workspaceId}
        file={file}
        variant="ghost"
        size="icon-sm"
        aria-label={`Download ${file.name}`}
        className="absolute top-1/2 right-1.5 z-10 -translate-y-1/2 text-muted-foreground"
      >
        <Download className="size-4" />
      </DownloadButton>
    </div>
  );
}
