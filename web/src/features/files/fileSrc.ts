import { useEffect, useState } from "react";

import { fileUrl } from "@/features/files/filesApi";
import { appTakesFiles, fileFromApp, inPanel, panelAuth } from "@/lib/panel";

/*
 * Showing and saving a file. In Kohda itself the browser loads it by its address, with the session cookie. An app's chat
 * panel has no cookie, only its own session token, and a plain <img> or link can't send that. So the panel fetches the
 * file and shows its own copy.
 */

export async function fetchFile(
  workspaceId: string,
  fileId: string,
  { download = false, signal }: { download?: boolean; signal?: AbortSignal } = {},
): Promise<Blob> {
  const url = fileUrl(workspaceId, fileId, download);
  const res = await fetch(url, { credentials: "include", headers: panelAuth(), signal });
  if (res.status === 404 && appTakesFiles()) return fileFromApp(fileId); // not Kohda's: the app has it
  if (!res.ok) throw new Error(String(res.status));
  return res.blob();
}

/** An address the browser can show for this file: undefined while it loads, null when it couldn't. */
export function useFileSrc(workspaceId: string, fileId: string): string | null | undefined {
  const direct = !inPanel();
  const url = fileUrl(workspaceId, fileId);
  const [copy, setCopy] = useState<{ of: string; src: string | null }>();
  useEffect(() => {
    if (direct) return;
    const abort = new AbortController();
    let made: string | undefined;
    fetchFile(workspaceId, fileId, { signal: abort.signal })
      .then((blob) => {
        if (abort.signal.aborted) return;
        made = URL.createObjectURL(blob);
        setCopy({ of: url, src: made });
      })
      .catch(() => !abort.signal.aborted && setCopy({ of: url, src: null }));
    return () => {
      abort.abort();
      if (made) URL.revokeObjectURL(made);
    };
  }, [direct, url, workspaceId, fileId]);
  if (direct) return url;
  return copy?.of === url ? copy.src : undefined;
}
