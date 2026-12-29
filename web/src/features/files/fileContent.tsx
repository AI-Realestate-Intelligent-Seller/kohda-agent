import { Loader2 } from "lucide-react";
import { type ComponentProps, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { fileUrl } from "@/features/files/filesApi";
import { fetchFile, useFileSrc } from "@/features/files/fileSrc";
import { inPanel } from "@/lib/panel";

type ImageProps = Omit<ComponentProps<"img">, "src"> & { workspaceId: string; fileId: string };

/** A picture from the person's files. */
export function FileImage({ workspaceId, fileId, alt, className, ...props }: ImageProps) {
  const src = useFileSrc(workspaceId, fileId);
  if (src) return <img src={src} alt={alt} className={className} {...props} />;
  if (!alt) return <span className={`${className} block bg-muted`} aria-hidden />; // a thumbnail
  return (
    <span
      className="flex h-40 w-56 max-w-full items-center justify-center gap-2 bg-muted px-3 text-center text-xs text-muted-foreground"
      role="status"
    >
      {src === null ? (
        "Couldn't load this picture."
      ) : (
        <>
          <Loader2 className="size-4 animate-spin" aria-hidden /> Loading the picture…
        </>
      )}
    </span>
  );
}

type DownloadProps = Omit<ComponentProps<typeof Button>, "onClick" | "asChild"> & {
  workspaceId: string;
  file: { id: string; name: string };
};

/** Saves a file. In an app's chat panel it never leaves the chat, even when it fails. */
export function DownloadButton({ workspaceId, file, children, ...props }: DownloadProps) {
  const [busy, setBusy] = useState(false);
  if (!inPanel())
    return (
      <Button asChild {...props}>
        <a href={fileUrl(workspaceId, file.id, true)}>{children}</a>
      </Button>
    );
  const save = async () => {
    setBusy(true);
    try {
      const src = URL.createObjectURL(await fetchFile(workspaceId, file.id, { download: true }));
      const link = document.createElement("a");
      link.href = src;
      link.download = file.name;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(src), 60_000);
    } catch {
      toast.error(`Couldn't download ${file.name}. Please try again.`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button type="button" {...props} onClick={() => void save()} disabled={busy} aria-busy={busy}>
      {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : children}
    </Button>
  );
}
