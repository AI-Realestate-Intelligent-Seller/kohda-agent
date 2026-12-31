/**
 * Kohda running as the chat panel inside an onboarded app (Phase 5): this page is an iframe on the app's pages,
 * opened by the app's script tag (public/kohda-panel.js).
 *
 * - There is no cookie in an iframe on another site: the panel session is a bearer token kept in memory (and in
 *   sessionStorage, so a reload in the same tab keeps it).
 * - App calls run on the app's page, with the person's own session: the panel asks the parent page over postMessage
 *   (only to the one origin Kohda checked), and the parent's script makes the fetch.
 */

import type { Attachment } from "@/api/types";
import type { AppColours } from "@/lib/panelColours";

/** How the app welcomes someone new (its AGENT.md 'welcome:'). */
export type PanelWelcome = {
  title: string;
  text: string;
  tour: string; // the app's page that starts its own tour, or ""
  connect: string[];
  topics: { label: string; ask: string }[];
};

export type PanelState = {
  publicId: string;
  session: string;
  origin: string; // the app's page, as Kohda checked it
  apiBase: string;
  workspaceId: string;
  colours: AppColours | null; // the app's own, from its code
  promptIdeas: string[]; // questions about the app, from onboarding
  welcome?: PanelWelcome | null;
  speak?: string; // where the app reads a text out in its own voice; empty = Kohda's voice
  uploads?: string; // where the app takes files ("/assistant/uploads"); empty = files stay in the chat
};

/** What the app's page says about the panel's box, and the colours it should have. */
export type PanelView = {
  dark: boolean;
  maximized: boolean;
  phone: boolean; // full screen, so nothing to maximize
  colours: AppColours | null;
  welcome: boolean; // showing the welcome: the app opened the chat for someone new, or they asked for it
  pick: string; // the app's own way to pick files ("From Google Drive"), or ""
};

export type BrowserCall = { method: string; path: string; body?: unknown };
export type BrowserResult = { status: number; body?: string; error?: string };
type Reply = BrowserResult & { item?: Attachment; items?: Attachment[]; blob?: Blob };

const KEY = "kohda-panel";
/** The chat for a public website's visitors (features/visitors): no session, whatever another panel in this tab has. */
const visiting = window.location.pathname.startsWith("/visit/");
let state: PanelState | null = null;

try {
  const saved = window.self !== window.top && !visiting ? sessionStorage.getItem(KEY) : null;
  state = saved ? (JSON.parse(saved) as PanelState) : null;
} catch {
  state = null;
}

// Opened by an app's script tag: /panel/<id> in an iframe, or a reload of the chat it went on to.
const framed =
  window.self !== window.top &&
  (state !== null || visiting || window.location.pathname.startsWith("/panel/pnl_"));
const watchers = new Set<() => void>();
let view: PanelView | null = framed
  ? {
      dark: window.matchMedia("(prefers-color-scheme: dark)").matches,
      maximized: false,
      phone: false,
      colours: state?.colours ?? null,
      welcome: false,
      pick: "",
    }
  : null;
/** On a public website: where the visitor is, and the website's main address. `stays`: its links open right there. */
let visited: { origin: string; home: string; stays: boolean } | null = null;
export const visitedSite = () => visited;
export const setVisitedSite = (site: typeof visited) => void (visited = site);

let opened = false; // the app opened the chat to welcome them (and wants to know they saw it)

/** Null outside an app's panel. */
export const panelView = () => view;

export function watchPanel(watcher: () => void) {
  watchers.add(watcher);
  return () => void watchers.delete(watcher);
}

function changeView(change: Partial<PanelView>) {
  if (!view) return;
  view = { ...view, ...change };
  watchers.forEach((w) => w());
}

/** The website's colours, once Kohda has checked its address. */
export const showColours = (colours: AppColours | null) => changeView({ colours });

export function showWelcome(on: boolean) {
  changeView({ welcome: on });
}

/** The welcome is on the screen. True when the app opened the chat for it: it isn't opened like that again. */
export function welcomeSeen(): boolean {
  if (!opened) return false;
  tellPage({ type: "kohda:welcomed" });
  return true;
}

export const inPanel = () => state !== null;
export const panelState = () => state;

export function setPanel(next: PanelState) {
  state = next;
  changeView({ colours: next.colours });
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
const waiting = new Map<string, { done: (r: Reply) => void; progress?: (fraction: number) => void }>();

window.addEventListener("message", (event: MessageEvent) => {
  if (!state || event.origin !== state.origin || event.source !== window.parent) return;
  const data = event.data as { type?: string; id?: string; loaded?: number } & Reply;
  const asked = data?.id ? waiting.get(data.id) : undefined;
  if (!asked) return;
  if (data.type === "kohda:progress") asked.progress?.(Number(data.loaded) || 0);
  if (data.type === "kohda:result") asked.done(data);
});

type AskOptions = {
  timeoutMs?: number; // 0 = as long as it takes
  progress?: (fraction: number) => void;
  signal?: AbortSignal;
};

/** Asks the app's page to do something. Never rejects: a failure comes back as status 0. */
function askPage(message: Record<string, unknown>, options: AskOptions = {}): Promise<Reply> {
  if (!state) return Promise.resolve({ status: 0, error: "Not in an app's panel." });
  const id = `c${++seq}`;
  const { origin, apiBase, uploads } = state;
  const { timeoutMs = 60_000, progress, signal } = options;
  return new Promise((resolve) => {
    let timer = 0;
    const done = (r: Reply) => {
      window.clearTimeout(timer);
      waiting.delete(id);
      resolve(r);
    };
    if (timeoutMs)
      timer = window.setTimeout(
        () => done({ status: 0, error: "The app's page didn't answer in time." }),
        timeoutMs,
      );
    waiting.set(id, { done, progress });
    signal?.addEventListener("abort", () => window.parent.postMessage({ type: "kohda:stop", id }, origin));
    window.parent.postMessage({ ...message, id, apiBase, uploads }, origin);
  });
}

/** One app call, made by the app's page. Changes get longer: making a picture or a song takes minutes. */
export async function callApp(call: BrowserCall): Promise<BrowserResult> {
  const timeoutMs = call.method === "GET" ? 60_000 : 290_000;
  const { status, body, error } = await askPage({ type: "kohda:call", call }, { timeoutMs });
  return { status, body, error };
}

/** The app takes files from this chat. */
export const appTakesFiles = () => !!state?.uploads;

/** Puts a file in the app, as the person. Rejects with a sentence for them. */
export async function sendToApp(
  file: Blob,
  name: string,
  progress?: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<Attachment> {
  const r = await askPage({ type: "kohda:upload", file, name }, { timeoutMs: 0, progress, signal });
  if (!r.item) throw new Error(r.error || "The app didn't take the file.");
  return r.item;
}

/** One of the person's files in the app. */
export async function fileFromApp(id: string): Promise<Blob> {
  const r = await askPage({ type: "kohda:file", file: id }, { timeoutMs: 120_000 });
  if (!r.blob) throw new Error(r.error || String(r.status));
  return r.blob;
}

/** A text read out by the app, in the app's own voice. Null when the app has none. Rejects when it couldn't. */
export function speakInApp(text: string, signal?: AbortSignal): Promise<Blob> | null {
  if (!state?.speak) return null;
  const { speak } = state;
  return askPage({ type: "kohda:speak", speak, text }, { signal }).then((r) => {
    if (!r.blob) throw new Error(r.error || `The app's voice answered ${r.status}.`);
    return r.blob;
  });
}

/** The app's own file picker. Resolves with what the person picked, already in the app. */
export async function pickInApp(): Promise<Attachment[]> {
  const r = await askPage({ type: "kohda:pick" }, { timeoutMs: 0 });
  if (r.error) throw new Error(r.error);
  return r.items ?? [];
}

if (framed) {
  // Looks only (size, light or dark), so it's taken before Kohda has checked the page's address.
  window.addEventListener("message", (event: MessageEvent) => {
    const data = event.data as { type?: string } & Partial<Record<keyof PanelView, unknown>>;
    if (event.source !== window.parent || data?.type !== "kohda:view") return;
    if ((data as { welcome?: unknown }).welcome === true && !opened) {
      opened = true;
      changeView({ welcome: true });
    }
    changeView({
      dark: data.dark === true,
      maximized: data.maximized === true,
      phone: data.phone === true,
      pick: typeof data.pick === "string" ? data.pick.slice(0, 40) : "",
    });
  });
  tellPage({ type: "kohda:view" });
}

/** Asks the app's page for the panel's box: its size, or minimize. Carries nothing private, so any page may hear it. */
export function tellPage(message: { type: `kohda:${string}` } & Record<string, unknown>) {
  if (framed) window.parent.postMessage(message, state?.origin ?? "*");
}

const CHAT = "kohda-panel-chat";

/** A link may load the app's page again, and this panel with it: the same chat opens then. */
export function keepChat() {
  try {
    sessionStorage.setItem(CHAT, JSON.stringify({ path: window.location.pathname, at: Date.now() }));
  } catch {
    // a new chat opens instead
  }
}

/** The chat to go on with in this workspace, right after such a link. */
export function keptChat(workspaceId: string): string | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(CHAT) ?? "null") as { path: string; at: number } | null;
    sessionStorage.removeItem(CHAT);
    const fits = kept && Date.now() - kept.at < 60_000 && kept.path.startsWith(`/w/${workspaceId}/chat/`);
    return fits ? kept.path : null;
  } catch {
    return null;
  }
}

/** The website's page the visitor is on. "" when it doesn't say (an older script, or Kohda's own page). */
export function visitedPage(): Promise<string> {
  if (!visited?.stays) return Promise.resolve("");
  return new Promise((resolve) => {
    const done = (page: string) => {
      window.clearTimeout(timer);
      window.removeEventListener("message", hear);
      resolve(/^\/[^\s<>"[\]]{0,299}$/.test(page) ? page : "");
    };
    const hear = (event: MessageEvent) => {
      const data = event.data as { type?: string; page?: unknown };
      if (event.source === window.parent && data?.type === "kohda:here")
        done(typeof data.page === "string" ? data.page : "");
    };
    const timer = window.setTimeout(() => done(""), 400);
    window.addEventListener("message", hear);
    tellPage({ type: "kohda:where" });
  });
}

/** Tells the app's page something (open state, unread answer…). */
export function tellApp(message: Record<string, unknown>) {
  if (state) window.parent.postMessage(message, state.origin);
}
