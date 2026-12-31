import type { MouseEvent } from "react";

import { keepChat, panelState, tellApp, tellPage, visitedSite } from "@/lib/panel";

export type LinkedFile = { id: string; name: string };

/** Links in an answer that mean one of the chat's files: opened in the files panel, not as a web address. */
export type FileLinks = {
  find: (href: string, label: string) => LinkedFile | undefined;
  open: (id: string) => void;
};

/**
 * The chat file a link means. Kohda doesn't know a file's web address, so a link to one may carry its id, its name, or
 * nothing usable (react-markdown empties addresses it doesn't trust).
 */
export function fileOf(
  href: string,
  label: string,
  here: LinkedFile[],
  all: LinkedFile[] = [],
): LinkedFile | undefined {
  let plain = href;
  try {
    plain = decodeURIComponent(href);
  } catch {
    /* a stray %: as it is */
  }
  const files = [...here, ...all];
  const byId = files.find((f) => plain.includes(f.id));
  if (byId) return byId;
  if (/^(https?:|mailto:|tel:|sms:)/i.test(plain)) return undefined; // a real address
  const words = label.trim().toLowerCase();
  const file = plain.split("/").pop()?.toLowerCase();
  return (
    files.find((f) => [words, file].includes(f.name.toLowerCase())) ??
    (!plain && here.length === 1 ? here[0] : undefined)
  );
}

/** The app page a link opens, as a path in the app; null for any other address, and for the app's own API. */
export function appPage(href: string): string | null {
  const app = panelState();
  if (!app) return sitePage(href);
  try {
    const url = new URL(pageHref(href));
    const api = app.apiBase.startsWith("/") ? app.apiBase : "/api";
    if (url.origin !== app.origin || `${url.pathname}/`.startsWith(`${api}/`)) return null;
    return url.pathname + url.search + url.hash;
  } catch {
    return null;
  }
}

/** The same on a public website, for its visitors: its page, wherever the website is open. */
function sitePage(href: string): string | null {
  const site = visitedSite();
  if (!site?.stays) return null;
  try {
    const url = new URL(pageHref(href));
    return [site.origin, site.home].includes(url.origin) ? url.pathname + url.search + url.hash : null;
  } catch {
    return null;
  }
}

/** For a link's onClick: an app page opens in the app itself, behind the chat, instead of in a new tab. */
export function openInApp(event: MouseEvent, href: string) {
  const path = appPage(href);
  if (!path || event.metaKey || event.ctrlKey || event.shiftKey) return;
  event.preventDefault();
  if (panelState()) {
    keepChat();
    tellApp({ type: "kohda:navigate", path });
  } else tellPage({ type: "kohda:navigate", path });
}

/** A page path ("/orders") in an app's chat panel is the app's page, not Kohda's. */
export function pageHref(href: string): string {
  const origin = panelState()?.origin ?? (visitedSite()?.home || visitedSite()?.origin);
  return origin && /^\/(?!\/)/.test(href) ? origin + href : href;
}
