import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { Attachment } from "@/api/types";
import { MAX_ATTACHMENTS, MAX_FILE_BYTES, uploadFile } from "@/features/files/filesApi";

export type PendingFile = {
  key: string;
  name: string;
  size: number;
  mimeType: string;
  progress: number;
  status: "uploading" | "ready" | "failed";
  error?: string;
  attachment?: Attachment;
  preview?: string; // object URL for image thumbnails
};

/** The files waiting to go with the next question: uploaded as soon as they're picked, with progress. */
export function useAttachments(workspaceId: string) {
  const [files, setFiles] = useState<PendingFile[]>([]);
  const aborts = useRef(new Map<string, AbortController>());

  const update = (key: string, patch: Partial<PendingFile>) =>
    setFiles((list) => list.map((f) => (f.key === key ? { ...f, ...patch } : f)));

  const add = useCallback(
    (picked: FileList | File[]) => {
      const incoming = Array.from(picked);
      setFiles((current) => {
        const room = MAX_ATTACHMENTS - current.length;
        if (incoming.length > room) toast.error(`Up to ${MAX_ATTACHMENTS} files per message.`);
        const accepted: PendingFile[] = [];
        for (const file of incoming.slice(0, Math.max(0, room))) {
          if (file.size > MAX_FILE_BYTES) {
            toast.error(`${file.name} is over 20 MB.`);
            continue;
          }
          const key = `${file.name}-${file.size}-${crypto.randomUUID()}`;
          const preview = file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined;
          accepted.push({
            key,
            name: file.name,
            size: file.size,
            mimeType: file.type,
            progress: 0,
            status: "uploading",
            preview,
          });
          const abort = new AbortController();
          aborts.current.set(key, abort);
          uploadFile(workspaceId, file, (p) => update(key, { progress: p }), abort.signal)
            .then((stored) =>
              update(key, {
                status: "ready",
                progress: 1,
                attachment: {
                  id: stored.id,
                  name: stored.name,
                  mimeType: stored.mimeType,
                  size: stored.size,
                },
              }),
            )
            .catch((error: unknown) => update(key, { status: "failed", error: errorMessage(error) }))
            .finally(() => aborts.current.delete(key));
        }
        return [...current, ...accepted];
      });
    },
    [workspaceId],
  );

  const remove = useCallback((key: string) => {
    aborts.current.get(key)?.abort();
    setFiles((list) => {
      const gone = list.find((f) => f.key === key);
      if (gone?.preview) URL.revokeObjectURL(gone.preview);
      return list.filter((f) => f.key !== key);
    });
  }, []);

  /** Hands over the uploaded files and empties the tray. */
  const take = useCallback((): Attachment[] => {
    const ready = files.flatMap((f) => (f.status === "ready" && f.attachment ? [f.attachment] : []));
    files.forEach((f) => f.preview && URL.revokeObjectURL(f.preview));
    setFiles([]);
    return ready;
  }, [files]);

  useEffect(() => {
    const pending = aborts.current;
    return () => pending.forEach((a) => a.abort());
  }, []);

  return {
    files,
    add,
    remove,
    take,
    uploading: files.some((f) => f.status === "uploading"),
    hasReady: files.some((f) => f.status === "ready"),
  };
}
