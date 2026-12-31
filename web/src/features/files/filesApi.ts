import { baseApi, WORKSPACE_HEADER, workspaceHeaders } from "@/api/baseApi";
import { apiErrorFrom, ApiError } from "@/api/errors";
import type { StoredFile } from "@/api/types";
import { config } from "@/lib/config";
import { panelAuth } from "@/lib/panel";

/** What Kohda accepts as an attachment (cloud/routes/uploads.py). */
export const ACCEPT = [
  "image/png",
  "image/jpeg",
  "image/gif",
  "image/webp",
  "image/heic",
  ".pdf",
  ".docx",
  ".xlsx",
  ".csv",
  ".tsv",
  ".txt",
  ".md",
  ".json",
  ".zip",
].join(",");

export const MAX_FILE_BYTES = 20 * 1024 * 1024;
export const MAX_ATTACHMENTS = 10;

export const filesApi = baseApi.injectEndpoints({
  endpoints: (build) => ({
    files: build.query<StoredFile[], { workspaceId: string; source?: StoredFile["source"] }>({
      query: ({ workspaceId, source }) => ({
        url: "/uploads",
        params: source ? { source } : undefined,
        headers: workspaceHeaders(workspaceId),
      }),
      providesTags: (_r, _e, { workspaceId }) => [{ type: "Files", id: workspaceId }],
    }),
  }),
});

export const { useFilesQuery } = filesApi;

/** The address of a file's bytes: for <img>, previews, and downloads (cookies carry the session,
 * so an app's chat panel goes through fileContent.tsx instead). */
export function fileUrl(workspaceId: string, fileId: string, download = false): string {
  const query = new URLSearchParams({ workspace: workspaceId, ...(download ? { download: "1" } : {}) });
  return `${config.apiUrl}/uploads/${encodeURIComponent(fileId)}/content?${query}`;
}

/**
 * Uploads one file, reporting progress (0-1). XMLHttpRequest rather than fetch, because fetch can't report upload
 * progress yet. Resolves with the stored file; rejects with an ApiError carrying Kohda's message.
 */
export function uploadFile(
  workspaceId: string,
  file: File,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<StoredFile> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${config.apiUrl}/uploads`);
    xhr.withCredentials = true;
    xhr.setRequestHeader(WORKSPACE_HEADER, workspaceId);
    for (const [name, value] of Object.entries(panelAuth())) xhr.setRequestHeader(name, value);
    xhr.responseType = "json";
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve(xhr.response as StoredFile)
        : reject(apiErrorFrom(xhr.status, xhr.response));
    xhr.onerror = () =>
      reject(new ApiError("Couldn't upload. Check your connection and try again.", 0, "network"));
    xhr.onabort = () => reject(new ApiError("Upload cancelled.", 0, "aborted"));
    signal?.addEventListener("abort", () => xhr.abort());
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10 * 1024 ? 1 : 0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export const isImage = (mime: string) => mime.startsWith("image/") && mime !== "image/svg+xml";
