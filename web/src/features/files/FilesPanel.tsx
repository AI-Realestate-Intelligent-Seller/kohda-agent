import { ArrowLeft, Download, FolderOpen, X } from "lucide-react";
import { useMemo } from "react";

import { useAppDispatch, useAppSelector } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { FileCard } from "@/features/files/FileCard";
import { FilePreview } from "@/features/files/FilePreview";
import { DownloadButton } from "@/features/files/fileContent";
import { useFilesQuery } from "@/features/files/filesApi";
import type { PanelFile } from "@/features/files/types";
import {
  fileOpened,
  filesPanelToggled,
  filesTabChosen,
  type FilesTab,
  selectFilesPanel,
} from "@/features/settings/uiSlice";
import { cn } from "@/lib/utils";

type Props = { workspaceId: string; made: PanelFile[]; attached: PanelFile[] };

const TABS: { id: FilesTab; label: string }[] = [
  { id: "chat", label: "This chat" },
  { id: "all", label: "All files" },
];

function Section({
  title,
  files,
  ...card
}: {
  title: string;
  files: PanelFile[];
  workspaceId: string;
  onOpen: (id: string) => void;
}) {
  if (!files.length) return null;
  return (
    <section>
      <h3 className="mb-2 text-xs font-medium text-muted-foreground">{title}</h3>
      <div className="space-y-2">
        {files.map((f) => (
          <FileCard key={f.id} file={f} {...card} />
        ))}
      </div>
    </section>
  );
}

function Empty({ text }: { text: string }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-14 text-center text-sm text-muted-foreground">
      <FolderOpen className="size-8 opacity-60" aria-hidden />
      {text}
    </div>
  );
}

/** The side panel of files: what Kohda made in this chat, everything in the workspace, and a preview of one. */
export function FilesPanel({ workspaceId, made, attached }: Props) {
  const dispatch = useAppDispatch();
  const panel = useAppSelector(selectFilesPanel);
  const all = useFilesQuery({ workspaceId }, { skip: panel.tab !== "all" && !panel.fileId });
  const open = (id: string) => dispatch(fileOpened(id));

  const workspaceFiles: PanelFile[] = useMemo(() => all.data ?? [], [all.data]);
  const current = useMemo(
    () =>
      panel.fileId ? [...made, ...attached, ...workspaceFiles].find((f) => f.id === panel.fileId) : undefined,
    [panel.fileId, made, attached, workspaceFiles],
  );

  return (
    <div className="flex h-full min-w-0 flex-col bg-background">
      <div className="flex h-12 shrink-0 items-center gap-1 border-b px-2">
        {current ? (
          <>
            <Button
              variant="ghost"
              size="icon"
              aria-label={panel.direct ? "Back to the chat" : "Back to files"}
              onClick={() => dispatch(fileOpened(null))}
            >
              <ArrowLeft className="size-4" />
            </Button>
            <h2 className="min-w-0 flex-1 truncate text-sm font-medium" title={current.name}>
              {current.name}
            </h2>
            <DownloadButton
              workspaceId={workspaceId}
              file={current}
              variant="ghost"
              size="icon"
              aria-label={`Download ${current.name}`}
            >
              <Download className="size-4" />
            </DownloadButton>
          </>
        ) : (
          <div role="tablist" aria-label="Files" className="flex flex-1 gap-0.5 rounded-lg bg-muted p-0.5">
            {TABS.map((t) => (
              <button
                key={t.id}
                role="tab"
                type="button"
                aria-selected={panel.tab === t.id}
                onClick={() => dispatch(filesTabChosen(t.id))}
                className={cn(
                  "flex-1 rounded-md px-3 py-1 text-xs font-medium text-muted-foreground transition-colors",
                  panel.tab === t.id && "bg-background text-foreground shadow-sm",
                )}
              >
                {t.label}
              </button>
            ))}
          </div>
        )}
        <Button
          variant="ghost"
          size="icon"
          aria-label="Close files"
          onClick={() => dispatch(filesPanelToggled(false))}
        >
          <X className="size-4" />
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {current ? (
          <FilePreview key={current.id} workspaceId={workspaceId} file={current} />
        ) : panel.tab === "chat" ? (
          made.length || attached.length ? (
            <div className="space-y-5 p-3">
              <Section title="Made by Kohda" files={made} workspaceId={workspaceId} onOpen={open} />
              <Section title="You attached" files={attached} workspaceId={workspaceId} onOpen={open} />
            </div>
          ) : (
            <Empty text="Files Kohda makes in this chat (charts, documents, audio) show up here." />
          )
        ) : all.isLoading ? (
          <div className="space-y-2 p-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-14 rounded-xl" />
            ))}
          </div>
        ) : workspaceFiles.length ? (
          <div className="space-y-5 p-3">
            <Section
              title="Made by Kohda"
              files={workspaceFiles.filter((f) => f.source === "kohda")}
              workspaceId={workspaceId}
              onOpen={open}
            />
            <Section
              title="Uploaded"
              files={workspaceFiles.filter((f) => f.source === "upload")}
              workspaceId={workspaceId}
              onOpen={open}
            />
          </div>
        ) : (
          <Empty text="No files in this workspace yet." />
        )}
      </div>
    </div>
  );
}
