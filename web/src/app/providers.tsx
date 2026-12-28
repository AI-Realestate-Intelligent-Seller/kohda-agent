import { type ReactNode, useEffect, useState } from "react";
import { Provider } from "react-redux";

import { useAppSelector } from "@/app/hooks";
import { makeStore } from "@/app/store";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { PanelLookSync } from "@/features/panel/PanelLookSync";
import { selectTheme } from "@/features/settings/uiSlice";

/** Puts .dark on <html> for the chosen theme, following the system setting when the choice is "system". */
function ThemeSync() {
  const theme = useAppSelector(selectTheme);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () =>
      document.documentElement.classList.toggle(
        "dark",
        theme === "dark" || (theme === "system" && media.matches),
      );
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [theme]);
  return <Toaster theme={theme} richColors closeButton position="bottom-right" />;
}

export function AppProviders({ children }: { children: ReactNode }) {
  const [store] = useState(() => makeStore());
  return (
    <Provider store={store}>
      <TooltipProvider delayDuration={300}>
        {children}
        <ThemeSync />
        <PanelLookSync />
      </TooltipProvider>
    </Provider>
  );
}
