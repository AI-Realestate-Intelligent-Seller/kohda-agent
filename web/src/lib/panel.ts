/**
 * Kohda running as the chat panel inside an onboarded app (Phase 5): this page is an iframe on the app's pages,
 * opened by the app's script tag (public/kohda-panel.js).
 *
 * - There is no cookie in an iframe on another site: the panel session is a bearer token kept in memory (and in
 *   sessionStorage, so a reload in the same tab keeps it).
 * - App calls run on the app's page, with the person's own session: the panel asks the parent page over postMessage
 *   (only to the one origin Kohda checked), and the parent's script makes the fetch.
 */

export type PanelState = {
  publicId: string;
  session: string;
  origin: string; // the app's page, as Kohda checked it
  apiBase: string;
  workspaceId: string;
};

export type BrowserCall = { method: string; path: string; body?: unknown };
export type BrowserResult = { status: number; body?: string; error?: string };

const KEY = "kohda-panel";
let state: PanelState | null = null;

try {
  const saved = window.self !== window.top ? sessionStorage.getItem(KEY) : null;
  state = saved ? (JSON.parse(saved) as PanelState) : null;
} catch {
  state = null;
}

export const inPanel = () => state !== null;
export const panelState = () => state;

export function setPanel(next: PanelState) {
  state = next;
  try {
    sessionStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    /* private mode: memory only */
  }
}

/** Added to every request to Kohda's API while in the panel. */
export function panelAuth(): Record<string, string> {
  return state ? { Authorization: `Bearer ${state.session}` } : {};
}

let seq = 0;
const waiting = new Map<string, (r: BrowserResult) => void>();

window.addEventListener("message", (event: MessageEvent) => {
  if (!state || event.origin !== state.origin || event.source !== window.parent) return;
  const data = event.data as { type?: string; id?: string } & BrowserResult;
  if (data?.type === "kohda:result" && data.id && waiting.has(data.id)) {
    waiting.get(data.id)!({ status: data.status, body: data.body, error: data.error });
    waiting.delete(data.id);
  }
});

/** One app call, made by the app's page. Never rejects: a failure comes back as status 0. */
export function callApp(call: BrowserCall, timeoutMs = 30_000): Promise<BrowserResult> {
  if (!state) return Promise.resolve({ status: 0, error: "Not in an app's panel." });
  const id = `c${++seq}`;
  const { origin } = state;
  return new Promise((resolve) => {
    const timer = window.setTimeout(() => {
      waiting.delete(id);
      resolve({ status: 0, error: "The app's page didn't answer in time." });
    }, timeoutMs);
    waiting.set(id, (r) => {
      window.clearTimeout(timer);
      resolve(r);
    });
    window.parent.postMessage({ type: "kohda:call", id, call, apiBase: state!.apiBase }, origin);
  });
}

/** Tells the app's page something (open state, unread answer…). */
export function tellApp(message: Record<string, unknown>) {
  if (state) window.parent.postMessage(message, state.origin);
}
