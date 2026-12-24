import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Markdown } from "@/features/chat/Markdown";
import { FileIcon } from "@/features/files/FileIcon";
import { fileUrl, isImage } from "@/features/files/filesApi";
import type { PanelFile } from "@/features/files/types";
import { panelAuth } from "@/lib/panel";

const TEXT_LIMIT = 200_000;

function isText(f: PanelFile) {
  return (
    f.mimeType.startsWith("text/") ||
    /json|xml|yaml|csv|tab-separated/.test(f.mimeType) ||
    /\.(md|txt|csv|tsv|json|ya?ml|log)$/i.test(f.name)
  );
}

function TextPreview({ url, markdown }: { url: string; markdown: boolean }) {
  const [state, setState] = useState<{ text?: string; failed?: boolean }>({});
  useEffect(() => {
    const abort = new AbortController();
    fetch(url, { credentials: "include", headers: panelAuth(), signal: abort.signal })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))
      .then((text) => setState({ text }))
      .catch((e: unknown) => {
        if (!abort.signal.aborted) setState({ failed: !!e });
      });
    return () => abort.abort();
  }, [url]);
  if (state.failed) return <p className="p-4 text-sm text-muted-foreground">Couldn't load this file.</p>;
  if (state.text === undefined)
    return (
      <div className="flex items-center gap-2 p-4 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> Loading…
      </div>
    );
  const text = state.text.length > TEXT_LIMIT ? `${state.text.slice(0, TEXT_LIMIT)}\n\n…` : state.text;
  return markdown ? (
    <div className="p-4 text-sm">
      <Markdown text={text} />
    </div>
  ) : (
    <pre className="p-4 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap">{text}</pre>
  );
}

/** Shows a file in the panel: picture, PDF, audio, video, text; anything else gets a download button. */
export function FilePreview({ workspaceId, file }: { workspaceId: string; file: PanelFile }) {
  const url = fileUrl(workspaceId, file.id);
  if (isImage(file.mimeType))
    return (
      <div className="flex h-full items-start justify-center overflow-auto bg-muted/30 p-4">
        <img src={url} alt={file.name} className="max-w-full rounded-md border shadow-sm" />
      </div>
    );
  if (file.mimeType === "application/pdf")
    return <iframe src={url} title={file.name} className="size-full border-0" />;
  if (file.mimeType.startsWith("audio/"))
    return (
      <div className="p-4">
        <audio src={url} controls className="w-full" />
      </div>
    );
  if (file.mimeType.startsWith("video/"))
    return (
      <div className="p-4">
        <video src={url} controls className="w-full rounded-md" />
      </div>
    );
  if (isText(file))
    return <TextPreview url={url} markdown={/markdown/.test(file.mimeType) || /\.md$/i.test(file.name)} />;
  return (
    <div className="flex flex-col items-center gap-3 p-10 text-center">
      <FileIcon mimeType={file.mimeType} name={file.name} className="size-10 text-muted-foreground" />
      <p className="text-sm text-muted-foreground">There's no preview for this kind of file.</p>
      <Button asChild size="sm" variant="outline">
        <a href={fileUrl(workspaceId, file.id, true)}>Download</a>
      </Button>
    </div>
  );
}
