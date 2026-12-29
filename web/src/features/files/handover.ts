import type { Attachment } from "@/api/types";
import { ApiError } from "@/api/errors";
import { fileUrl, MAX_FILE_BYTES, uploadFile } from "@/features/files/filesApi";
import {
  appTakesFiles,
  type BrowserCall,
  type BrowserResult,
  callApp,
  fileFromApp,
  panelAuth,
  sendToApp,
} from "@/lib/panel";

/*
 * Files between the chat and the app around it (an app whose AGENT.md has 'api: uploads:').
 *
 * What Kohda can read (pictures, documents) is kept by Kohda, so it can look at it. Everything else (videos, sound, big
 * files) goes straight to the app. Both give a file an id like "up:…". When a change is about to run in the app, each of
 * Kohda's files named in it is put in the app first, and the app's own id takes its place.
 */

const FILE_ID = /^up:[\w-]{10,40}$/;
/** A file's id here → the promise of its id in the app. Kept while the panel is open. */
const inApp = new Map<string, Promise<string>>();

const sound = (mime: string) => /^(video|audio)\//.test(mime);

/** A file the person picked for their next question: kept where it can be used. */
export async function attachFile(
  workspaceId: string,
  file: File,
  progress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<Attachment> {
  const toApp = async () => {
    const item = await sendToApp(file, file.name, progress, signal);
    inApp.set(item.id, Promise.resolve(item.id));
    return item;
  };
  if (appTakesFiles() && (file.size > MAX_FILE_BYTES || sound(file.type))) return toApp();
  try {
    return await uploadFile(workspaceId, file, progress, signal);
  } catch (error) {
    if (appTakesFiles() && error instanceof ApiError && error.status === 415) return toApp(); // Kohda can't read this kind
    throw error;
  }
}

/** A file picked in the app: Kohda gets a copy when it can read it. Otherwise the app's own file will do. */
export async function attachPicked(workspaceId: string, item: Attachment): Promise<Attachment> {
  inApp.set(item.id, Promise.resolve(item.id));
  if (sound(item.mimeType) || !item.size || item.size > MAX_FILE_BYTES) return item;
  try {
    const file = new File([await fileFromApp(item.id)], item.name, { type: item.mimeType });
    const copy = await uploadFile(workspaceId, file, () => undefined);
    inApp.set(copy.id, Promise.resolve(item.id));
    return { id: copy.id, name: copy.name, mimeType: copy.mimeType, size: copy.size };
  } catch {
    return item;
  }
}

/** The app's id for a file: put there the first time it's needed. */
function idInApp(workspaceId: string, id: string): Promise<string> {
  const known = inApp.get(id);
  if (known) return known;
  const moving = (async () => {
    const res = await fetch(fileUrl(workspaceId, id, true), { credentials: "include", headers: panelAuth() });
    if (res.status === 404) return id; // not Kohda's: it's the app's own already
    if (!res.ok) throw new Error(`Kohda couldn't open the file (${res.status}).`);
    const name = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get("Content-Disposition") ?? "")?.[1];
    const type = res.headers.get("X-File-Type") ?? "application/octet-stream";
    const file = new Blob([await res.arrayBuffer()], { type });
    return (await sendToApp(file, name ? decodeURIComponent(name) : "file")).id;
  })();
  inApp.set(id, moving);
  moving.catch(() => inApp.delete(id)); // tried again next time
  return moving;
}

async function withAppIds(workspaceId: string, value: unknown): Promise<unknown> {
  if (typeof value === "string") return FILE_ID.test(value) ? idInApp(workspaceId, value) : value;
  if (Array.isArray(value)) return Promise.all(value.map((v) => withAppIds(workspaceId, v)));
  if (value && typeof value === "object")
    return Object.fromEntries(
      await Promise.all(
        Object.entries(value).map(async ([k, v]) => [k, await withAppIds(workspaceId, v)] as const),
      ),
    );
  return value;
}

/** One call in the app, with the chat's files put there first. If a file can't be, the call isn't made. */
export async function callWithFiles(workspaceId: string, call: BrowserCall): Promise<BrowserResult> {
  if (!appTakesFiles() || call.method === "GET") return callApp(call);
  try {
    return await callApp({ ...call, body: await withAppIds(workspaceId, call.body) });
  } catch (error) {
    const why = error instanceof Error ? error.message : "";
    return {
      status: 0,
      error: `Nothing was changed: an attached file couldn't be sent to the app. ${why}`.trim(),
    };
  }
}
