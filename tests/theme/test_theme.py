"""kohda-theme scan: reading a frontend's theme into the agent's THEME.md (docs/theme-installation.md)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from kohda.theme.cli import main
from kohda.theme.colors import Color, contrast, fix_contrast, parse
from kohda.theme.scan import BadInput, NoTheme, read_theme_file, scan

HUB_FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
TODAY = date(2026, 12, 21)


def make(tmp_path: Path, files: dict[str, str]) -> tuple[Path, Path]:
    fe, agent = tmp_path / "frontend", tmp_path / "agent"
    agent.mkdir()
    for name, text in files.items():
        (fe / name).parent.mkdir(parents=True, exist_ok=True)
        (fe / name).write_text(text)
    return fe, agent


# ---- colors ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("value, hex_", [
    ("#fff", "#FFFFFF"), ("#9C7434", "#9C7434"), ("#ffffff1a", "#FFFFFF1A"), ("white", "#FFFFFF"),
    ("rgb(255, 0, 0)", "#FF0000"), ("rgb(0 128 0 / 50%)", "#00800080"),
    ("hsl(0, 100%, 50%)", "#FF0000"), ("0 100% 50%", "#FF0000"), ("222.2 47.4% 11.2%", "#0F172A"),
    ("oklch(1 0 0)", "#FFFFFF"), ("oklch(0% 0 0)", "#000000"), ("oklch(1 0 0 / 10%)", "#FFFFFF1A"),
])
def test_parse_formats(value, hex_):
    assert parse(value).hex() == hex_


def test_parse_rejects_what_it_cant_read():
    assert parse("color-mix(in oklch, red, blue)") is None and parse("#12345") is None and parse("tomato") is None


def test_oklch_round_trip_and_contrast():
    gold = parse("#9C7434")
    assert Color.from_oklch(*gold.oklch()).hex() == "#9C7434"
    assert round(contrast(Color(0, 0, 0), Color(1, 1, 1)), 1) == 21.0


def test_fix_contrast_never_flips():
    gold = parse("#9C7434")
    assert fix_contrast(Color(1, 1, 1), gold) is None  # white can't get lighter: left for the notes
    grey = fix_contrast(parse("#999999"), Color(1, 1, 1))
    assert grey is not None and contrast(grey, Color(1, 1, 1)) >= 4.5 and grey.oklch()[0] < parse("#999999").oklch()[0]


# ---- the scan ----------------------------------------------------------------------------------------------------
SHADCN = """
@tailwind base;
@layer base {
  :root { --background: 0 0% 100%; --foreground: 222.2 84% 4.9%; --primary: 221 83% 53%;
          --primary-foreground: 210 40% 98%; --card: 0 0% 100%; --border: 214 32% 91%;
          --muted-foreground: 215 16% 47%; --radius: 0.5rem; }
  .dark { --background: 222.2 84% 4.9%; --foreground: 210 40% 98%; --primary: 217 91% 60%; }
  body { font-family: Inter, sans-serif; }
}
"""


def test_shadcn_v3_light_and_dark(tmp_path):
    fe, agent = make(tmp_path, {"src/index.css": SHADCN, "src/App.tsx": '<b className="bg-primary text-primary-foreground"/>'})
    r = scan(fe, agent, shown_as="../frontend", today=TODAY)
    light, dark = r.data["light"], r.data["dark"]
    assert light["accent"] == parse("hsl(221 83% 53%)").hex() and light["background"] == "#FFFFFF"
    assert dark["accent"] == parse("hsl(217 91% 60%)").hex() and dark["surface"] == light["surface"]  # inherited from :root
    assert r.data["radius"] == "0.5rem" and r.data["font"] == '"Inter", sans-serif'
    assert r.data["dark_selector"] == ".dark" and r.data["source"] == ["../frontend/src/index.css"]
    assert r.data["generated"] == "2026-12-21" and r.data["locked"] == []
    assert read_theme_file_text(r.text)["light"] == light


def read_theme_file_text(text: str) -> dict:
    import yaml

    return yaml.safe_load(text.split("---\n")[1])


def test_most_used_color_wins(tmp_path):
    css = ":root { --primary: #2563EB; --brand: #E11D48; --background: #fff; --foreground: #111; }"
    uses = '<a className="bg-brand hover:text-brand"/> <i style={{color: "var(--brand)"}}/> <b className="bg-primary"/>'
    fe, agent = make(tmp_path, {"src/index.css": css, "src/A.tsx": uses})
    r = scan(fe, agent, today=TODAY)
    assert r.data["light"]["accent"] == "#E11D48"
    assert any("--brand (#E11D48), used 3 times" in n for n in r.notes)
    assert any("not chosen: --primary" in n for n in r.notes)


def test_typed_hex_counts_and_ties_go_to_primary(tmp_path):
    css = ":root { --primary: #2563EB; --brand: #E11D48; --background: #fff; --foreground: #111; }"
    fe, agent = make(tmp_path, {"src/index.css": css, "src/A.tsx": '"bg-[#E11D48]" "text-[#e11d48]/50" "bg-primary"'})
    assert scan(fe, agent, today=TODAY).data["light"]["accent"] == "#E11D48"  # 2 typed hex beat 1 class
    (fe / "src/A.tsx").write_text('"bg-brand" "bg-primary"')
    assert scan(fe, agent, today=TODAY).data["light"]["accent"] == "#2563EB"  # tie → primary


def test_black_primary_is_not_the_accent_when_a_brand_color_exists(tmp_path):
    css = ":root { --primary: oklch(0.205 0 0); --brand: #0EA5E9; --background: #fff; --foreground: #111; }"
    fe, agent = make(tmp_path, {"src/index.css": css, "src/A.tsx": '"bg-primary bg-primary bg-primary"'})
    r = scan(fe, agent, today=TODAY)
    assert r.data["light"]["accent"] == "#0EA5E9" and any("black, white or grey" in n for n in r.notes)


def test_missing_colors_are_worked_out(tmp_path):
    fe, agent = make(tmp_path, {"src/index.css": ":root { --primary: #2563EB; --background: #ffffff; --foreground: #111111; }"})
    light = scan(fe, agent, today=TODAY).data["light"]
    assert light["surface"] == "#FFFFFF" and light["on_accent"] == "#FFFFFF"
    assert parse(light["header"]).oklch()[0] == pytest.approx(0.2, abs=0.01)
    assert parse(light["accent_hover"]).oklch()[0] < parse(light["accent"]).oklch()[0]
    assert contrast(parse(light["muted"]), parse(light["background"])) >= 4.5


def test_tailwind_config_with_css_variables(tmp_path):
    config = """export default { theme: { extend: {
      colors: { primary: { DEFAULT: "hsl(var(--primary))", foreground: "hsl(var(--primary-foreground))" },
                background: "hsl(var(--background))", foreground: 'hsl(var(--foreground))' },
      fontFamily: { sans: ["Plus Jakarta Sans", ...defaultTheme.fontFamily.sans] },
      borderRadius: { lg: "var(--radius)" } } } }"""
    css = ":root { --primary: 160 84% 39%; --primary-foreground: 0 0% 100%; --background: 0 0% 100%; " \
          "--foreground: 0 0% 9%; --radius: 0.75rem; }"
    fe, agent = make(tmp_path, {"tailwind.config.ts": config, "src/globals.css": css})
    r = scan(fe, agent, today=TODAY)
    assert r.data["light"]["accent"] == parse("hsl(160 84% 39%)").hex()
    assert r.data["font"] == '"Plus Jakarta Sans"' and r.data["radius"] == "0.75rem"


def test_mui_palette(tmp_path):
    theme = """import { createTheme } from "@mui/material";
    export const theme = createTheme({ palette: {
      primary: { main: "#6D28D9", dark: "#4C1D95", light: "#C4B5FD", contrastText: "#fff" },
      background: { default: "#FAFAFA", paper: "#FFFFFF" }, text: { primary: "#1F1F1F", secondary: "#555555" },
      divider: "#E5E5E5" } });"""
    fe, agent = make(tmp_path, {"src/theme.ts": theme})
    light = scan(fe, agent, today=TODAY).data["light"]
    assert (light["accent"], light["accent_hover"], light["accent_soft"], light["on_accent"]) == ("#6D28D9", "#4C1D95", "#C4B5FD", "#FFFFFF")
    assert (light["background"], light["surface"], light["border"], light["muted"]) == ("#FAFAFA", "#FFFFFF", "#E5E5E5", "#555555")


def test_dark_from_media_query(tmp_path):
    css = ":root { --primary: #2563EB; --background: #fff; --foreground: #111; }\n" \
          "@media (prefers-color-scheme: dark) { :root { --background: #0b0b0b; --foreground: #eee; } }"
    fe, agent = make(tmp_path, {"src/index.css": css})
    r = scan(fe, agent, today=TODAY)
    assert r.data["dark"]["background"] == "#0B0B0B" and r.data["dark_selector"] == "@media (prefers-color-scheme: dark)"


def test_locked_values_survive_unless_forced(tmp_path):
    fe, agent = make(tmp_path, {"src/index.css": ":root { --primary: #2563EB; --background: #fff; --foreground: #111; }"})
    (agent / "THEME.md").write_text("---\nlight:\n  accent: '#FF0000'\nlocked: [light.accent]\n---\nold\n")
    r = scan(fe, agent, today=TODAY)
    assert r.data["light"]["accent"] == "#FF0000" and r.data["locked"] == ["light.accent"]
    forced = scan(fe, agent, force=True, today=TODAY)
    assert forced.data["light"]["accent"] == "#2563EB" and forced.data["locked"] == ["light.accent"]


def test_no_theme_and_bad_input(tmp_path):
    fe, agent = make(tmp_path, {"src/App.tsx": '<div className="bg-[#123456]"/>', "src/a.css": ".x { color: red; }"})
    with pytest.raises(NoTheme):
        scan(fe, agent)
    (fe / "src/a.css").write_text(":root { --primary: #2563EB; }")
    with pytest.raises(NoTheme, match="background, foreground"):
        scan(fe, agent)
    (fe / "src/a.css").write_text(":root { --primary: #2563EB;")
    with pytest.raises(BadInput):
        scan(fe, agent)
    with pytest.raises(BadInput):
        scan(tmp_path / "nope", agent)
    (agent / "THEME.md").write_text("---\nlight: [unclosed\n---\n")
    (fe / "src/a.css").write_text(":root { --primary: #2563EB; --background: #fff; --foreground: #111; }")
    with pytest.raises(BadInput):
        read_theme_file(agent / "THEME.md")


# ---- the command -------------------------------------------------------------------------------------------------
def test_cli_exit_codes_and_writing(tmp_path, capsys):
    fe, agent = make(tmp_path, {"src/App.tsx": "x"})
    assert main(["scan", "--frontend", str(fe), "--agent-dir", str(agent)]) == 1
    assert main(["scan", "--frontend", str(tmp_path / "nope"), "--agent-dir", str(agent)]) == 2
    (fe / "src/index.css").write_text(":root { --primary: #2563EB; --background: #fff; --foreground: #111; }")
    assert main(["scan", "--frontend", str(fe), "--agent-dir", str(agent), "--dry-run"]) == 0
    assert not (agent / "THEME.md").exists() and "accent: '#2563EB'" in capsys.readouterr().out
    assert main(["scan", "--frontend", str(fe), "--agent-dir", str(agent)]) == 0
    assert read_theme_file(agent / "THEME.md")["light"]["accent"] == "#2563EB"


@pytest.mark.skipif(not (HUB_FRONTEND / "src" / "index.css").is_file(), reason="the Hub frontend isn't next to kohda/")
def test_the_hub_frontend(tmp_path):
    r = scan(HUB_FRONTEND, tmp_path, today=TODAY)
    assert r.data["light"] == {
        "accent": "#9C7434", "on_accent": "#FFFFFF", "accent_hover": "#7A5A26", "accent_soft": "#D9BC8C",
        "header": "#0A0A0A", "on_header": "#FFFFFF", "background": "#F7F5F1", "foreground": "#3A3833",
        "surface": "#FFFFFF", "border": "#E6E1D8", "muted": "#4F4B44",
    }
    assert r.data["radius"] == "0.625rem" and r.data["font"] == '"Mada", system-ui, sans-serif'
    assert r.data["dark"]["accent"] == "#FFFFFF"  # .dark sets --primary to var(--color-white)
