import { panelLook } from "@/lib/panelColours";

const light = {
  accent: "#FACC15",
  on_accent: "#111111",
  background: "#FFFFFF",
  foreground: "#111111",
};
const dark = { ...light, background: "#0B0B0B", foreground: "#F5F5F5" };

describe("panelLook", () => {
  it("uses the app's colours and follows its light or dark page", () => {
    const day = panelLook({ light, dark, font: '"Poppins", sans-serif' }, false);
    expect(day.dark).toBe(false);
    expect(day.vars["--primary"]).toBe("#FACC15");
    expect(day.vars["--panel-header"]).toBe("#FACC15");
    expect(day.font).toBe('"Poppins", "Inter Variable", sans-serif');
    const night = panelLook({ light, dark }, true);
    expect(night.dark).toBe(true);
    expect(night.vars["--background"]).toBe("#0B0B0B");
  });

  it("keeps an app's only theme, whatever the page says", () => {
    expect(panelLook({ light, dark: {} }, true)).toMatchObject({
      dark: false,
      vars: { "--background": "#FFFFFF" },
    });
    expect(panelLook({ light: dark, dark: {} }, false).dark).toBe(true);
  });

  it("doesn't write small text in a colour too pale to read", () => {
    expect(panelLook({ light, dark: {} }, false).vars["--panel-link"]).toBe("#111111");
    const blue = { ...light, accent: "#1D4ED8" };
    expect(panelLook({ light: blue, dark: {} }, false).vars["--panel-link"]).toBe("#1D4ED8");
  });

  it("falls back to Kohda's own colours when none were found or they aren't colours", () => {
    expect(panelLook(null, true)).toEqual({ dark: true, vars: {}, font: "" });
    expect(panelLook({ light: { ...light, accent: "url(x)" }, dark: {} }, false).vars).toEqual({});
  });
});
