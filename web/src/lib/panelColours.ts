/** The app's colours, as Kohda read them from its code (theme/scan.py), turned into this app's CSS variables. */

type Shades = Record<string, string>;
export type AppColours = { light: Shades; dark: Shades; font?: string };
export type PanelLook = { dark: boolean; vars: Record<string, string>; font: string };

const HEX = /^#[0-9a-f]{6}([0-9a-f]{2})?$/i;
const GENERIC =
  /^(serif|sans-serif|monospace|cursive|fantasy|system-ui|ui-[a-z-]+|-apple-system|emoji|math)$/i;

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

/** The app's fonts first, then Kohda's own (an app's font shows only when the device has it). */
function fontStack(font: string | undefined): string {
  const names = (font ?? "")
    .split(",")
    .map((n) => n.trim().replace(/^["']|["']$/g, ""))
    .filter((n) => /^[\w -]+$/.test(n) && !GENERIC.test(n));
  return names.length ? [...names.map((n) => `"${n}"`), '"Inter Variable"', "sans-serif"].join(", ") : "";
}

/**
 * How the panel looks inside the app. `appDark`: the app's page is dark right now. An app with one theme only keeps
 * it either way, and one whose colours weren't found gets Kohda's own, light or dark like the page.
 */
export function panelLook(colours: AppColours | null | undefined, appDark: boolean): PanelLook {
  const dark = colours?.dark ?? {};
  const shades = appDark && HEX.test(dark.background ?? "") ? dark : (colours?.light ?? {});
  const c = (key: string) => (HEX.test(shades[key] ?? "") ? shades[key]! : null);
  const accent = c("accent");
  const background = c("background");
  const foreground = c("foreground");
  if (!accent || !background || !foreground) return { dark: appDark, vars: {}, font: "" };

  const mix = (over: string, share: number) => `color-mix(in oklab, ${over} ${share}%, ${background})`;
  const surface = c("surface") ?? background;
  const border = c("border") ?? mix(foreground, 12);
  return {
    dark: luminance(background) < 0.18,
    font: fontStack(colours?.font),
    vars: {
      "--background": background,
      "--foreground": foreground,
      "--card": surface,
      "--card-foreground": foreground,
      "--popover": surface,
      "--popover-foreground": foreground,
      "--primary": accent,
      "--primary-foreground": c("on_accent") ?? background,
      "--secondary": mix(foreground, 6),
      "--secondary-foreground": foreground,
      "--muted": mix(foreground, 5),
      "--muted-foreground": c("muted") ?? mix(foreground, 65),
      "--accent": mix(accent, 12),
      "--accent-foreground": foreground,
      "--border": border,
      "--input": border,
      "--ring": accent,
      "--sidebar": mix(foreground, 3),
      "--sidebar-foreground": foreground,
      "--sidebar-border": border,
      "--panel-header": accent, // the same colour as the chat button
      "--panel-on-header": c("on_accent") ?? background,
      // a pale brand colour is fine on a button, not as small text
      "--panel-link": contrast(accent, background) >= 4.5 ? accent : foreground,
    },
  };
}
