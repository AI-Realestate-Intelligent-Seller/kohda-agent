/**
 * Kohda running as the chat panel inside an onboarded app (Phase 5): this page is an iframe on the app's pages,
 * opened by the app's script tag (public/kohda-panel.js).
 *
 * - There is no cookie in an iframe on another site: the panel session is a bearer token kept in memory (and in
 *   sessionStorage, so a reload in the same tab keeps it).
 * - App calls run on the app's page, with the person's own session: the panel asks the parent page over postMessage
 *   (only to the one origin Kohda checked), and the parent's script makes the fetch.
 */

import type { AppColours } from "@/lib/panelColours";

export type PanelState = {
  publicId: string;
  session: string;
  origin: string; // the app's page, as Kohda checked it
  apiBase: string;
  workspaceId: string;
  colours: AppColours | null; // the app's own, from its code
  promptIdeas: string[]; // questions about the app, from onboarding
};

/** What the app's page says about the panel's box, and the colours it should have. */
export type PanelView = {
  dark: boolean;
  maximized: boolean;
  phone: boolean; // full screen, so nothing to maximize
  colours: AppColours | null;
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

// Opened by an app's script tag: /panel/<id> in an iframe, or a reload of the chat it went on to.
const framed =
  window.self !== window.top && (state !== null || window.location.pathname.startsWith("/panel/pnl_"));
const watchers = new Set<() => void>();
let view: PanelView | null = framed
  ? {
      dark: window.matchMedia("(prefers-color-scheme: dark)").matches,
      maximized: false,
      phone: false,
      colours: state?.colours ?? null,
    }
  : null;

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

if (framed) {
  // Looks only (size, light or dark), so it's taken before Kohda has checked the page's address.
  window.addEventListener("message", (event: MessageEvent) => {
    const data = event.data as { type?: string } & Partial<Record<keyof PanelView, unknown>>;
    if (event.source !== window.parent || data?.type !== "kohda:view") return;
    changeView({
      dark: data.dark === true,
      maximized: data.maximized === true,
      phone: data.phone === true,
    });
  });
  tellPage({ type: "kohda:view" });
}

/** Asks the app's page for the panel's box: its size, or minimize. Carries nothing private, so any page may hear it. */
export function tellPage(message: { type: `kohda:${string}` } & Record<string, unknown>) {
  if (framed) window.parent.postMessage(message, state?.origin ?? "*");
}

/** Tells the app's page something (open state, unread answer…). */
export function tellApp(message: Record<string, unknown>) {
  if (state) window.parent.postMessage(message, state.origin);
}
