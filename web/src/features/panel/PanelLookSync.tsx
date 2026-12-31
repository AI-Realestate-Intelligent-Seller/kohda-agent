import { useEffect, useSyncExternalStore } from "react";

import { useAppDispatch } from "@/app/hooks";
import { themeFollowed } from "@/features/settings/uiSlice";
import { panelView, watchPanel } from "@/lib/panel";
import { previewView } from "@/lib/preview";
import { panelLook } from "@/lib/panelColours";

/** In an app's chat panel, or its preview on the project's page: the app's colours and font, light or dark like its page. Nothing anywhere else. */
export function PanelLookSync() {
  const view = useSyncExternalStore(watchPanel, panelView);
  const dispatch = useAppDispatch();
  useEffect(() => {
    const preview = previewView();
    if (!view && !preview) return;
    const look = view
      ? panelLook(view.colours, view.dark)
      : panelLook(preview?.colours, window.matchMedia("(prefers-color-scheme: dark)").matches);
    const root = document.documentElement;
    root.dataset.panel = "";
    for (const [name, value] of Object.entries(look.vars)) root.style.setProperty(name, value);
    root.style.fontFamily = look.font;
    dispatch(themeFollowed(look.dark ? "dark" : "light"));
    return () => {
      for (const name of Object.keys(look.vars)) root.style.removeProperty(name);
    };
  }, [view, dispatch]);
  return null;
}
