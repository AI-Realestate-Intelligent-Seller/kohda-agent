/**
 * The live preview on a project's page: Kohda's own chat in an iframe, in the app's colours. The iframe's name says it
 * is one and carries the colours, so it still knows after moving to another page or reloading.
 */

import type { AppColours } from "@/lib/panelColours";

const NAME = "kohda-preview:";

export const previewName = (colours: AppColours | null) => NAME + JSON.stringify(colours);

/** What an iframe's name says: null when it isn't a preview. */
export function readPreview(name: string): { colours: AppColours | null } | null {
  if (!name.startsWith(NAME)) return null;
  try {
    return { colours: JSON.parse(name.slice(NAME.length)) as AppColours | null };
  } catch {
    return { colours: null };
  }
}

const preview = window.self !== window.top ? readPreview(window.name) : null;

/** Null outside a preview. */
export const previewView = () => preview;
