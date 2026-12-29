"""Read a React frontend's theme and turn it into the agent's THEME.md (docs/theme-installation.md).

Sources, earlier wins: CSS variables in global CSS (`:root`, `.dark`), the Tailwind config, a theme object
(MUI `palette`). Names are matched to Kohda's colors, the accent is the brand color used most in the frontend, missing
colors are worked out from the others, and text colors are nudged until they pass WCAG AA contrast.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from kohda.theme.colors import Color, contrast, fix_contrast, parse, readable_on

THEME_FILE = "THEME.md"
SKIP_DIRS = {"node_modules", "dist", "build", "out", "coverage", ".git", ".next", ".turbo", ".vercel"}
SOURCE_DIRS = ("src", "app", "styles")
CODE_EXT = {".ts", ".tsx", ".js", ".jsx", ".css"}
GLOBAL_CSS_FIRST = ("index.css", "globals.css", "global.css", "app.css", "main.css", "styles.css")
TAILWIND_CONFIGS = ("tailwind.config.ts", "tailwind.config.js", "tailwind.config.mjs", "tailwind.config.cjs")

LIGHT_SELECTORS = {":root", "html", ":host"}
DARK_SELECTORS = {".dark", ":root.dark", "html.dark", ".dark:root", '[data-theme="dark"]', "[data-theme='dark']",
                  "[data-theme=dark]", ':root[data-theme="dark"]', 'html[data-theme="dark"]', '[data-mode="dark"]',
                  ".theme-dark"}
DARK_MEDIA = "@media (prefers-color-scheme: dark)"

# Brand-like names that may be the accent. The one used most wins (near-black, white and grey ones don't count).
ACCENT_CANDIDATES = ("--primary", "--brand", "--brand-primary", "--accent-color", "--accent", "--secondary",
                     "colors.primary", "colors.brand", "colors.accent", "colors.secondary",
                     "palette.primary.main", "palette.secondary.main")
# Kohda color → host names, first found wins. `{a}` is the chosen accent's own name (e.g. --brand → --brand-hover).
NAMES: dict[str, tuple[str, ...]] = {
    "on_accent": ("{a}-foreground", "{a}.foreground", "{a}.contrastText", "--primary-foreground",
                  "colors.primary.foreground", "palette.primary.contrastText"),
    "accent_hover": ("{a}-hover", "{a}.hover", "{a}.dark", "--primary-hover", "colors.primary.hover"),
    "accent_soft": ("{a}-soft", "{a}.soft", "{a}.light", "--primary-soft", "colors.primary.soft"),
    "header": ("--header", "colors.header"),
    "on_header": ("--header-foreground", "colors.header.foreground"),
    "background": ("--background", "colors.background", "palette.background.default"),
    "foreground": ("--foreground", "colors.foreground", "palette.text.primary"),
    "surface": ("--card", "--popover", "colors.card", "colors.card.DEFAULT", "palette.background.paper"),
    "border": ("--border", "--input", "colors.border", "palette.divider"),
    "muted": ("--muted-foreground", "colors.muted.foreground", "palette.text.secondary"),
}
ORDER = ("accent", "on_accent", "accent_hover", "accent_soft", "header", "on_header",
         "background", "foreground", "surface", "border", "muted")
REQUIRED = ("accent", "background", "foreground")
CLASS_PREFIXES = "bg|text|border|ring|ring-offset|fill|stroke|outline|from|to|via|decoration|accent|caret|shadow|divide|placeholder"


class ThemeError(Exception):
    exit_code = 2


class NoTheme(ThemeError):
    """Nothing to copy: the frontend needs a theme first (Step 1b of the guide)."""
    exit_code = 1


class BadInput(ThemeError):
    exit_code = 2


@dataclass
class Result:
    path: Path
    data: dict[str, Any]
    notes: list[str]
    text: str


# ==== CSS ========================================================================================================
@dataclass
class Block:
    ancestors: tuple[str, ...]
    selector: str
    decls: dict[str, str]


def css_blocks(text: str, where: str = "css") -> list[Block]:
    """Every rule block with its declarations and the blocks around it (@media, @layer, …)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    blocks: list[Block] = []
    stack: list[tuple[str, dict[str, str]]] = []
    buf: list[str] = []
    quote = ""

    def declare() -> None:
        part = "".join(buf)
        buf.clear()
        if stack and ":" in part:
            name, value = part.split(":", 1)
            name = name.strip()
            if name and not name.startswith("@"):
                stack[-1][1][name] = value.replace("!important", "").strip()

    for ch in text:
        if quote:
            buf.append(ch)
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == "{":
            stack.append((" ".join("".join(buf).split()), {}))
            buf.clear()
        elif ch == "}":
            if not stack:
                raise BadInput(f"{where}: a '}}' has no matching '{{'.")
            declare()
            selector, decls = stack.pop()
            blocks.append(Block(tuple(s for s, _ in stack), selector, decls))
        elif ch == ";":
            declare()
        else:
            buf.append(ch)
    if stack:
        raise BadInput(f"{where}: a '{{' is never closed.")
    return blocks


@dataclass
class Css:
    light: dict[str, str] = field(default_factory=dict)
    dark: dict[str, str] = field(default_factory=dict)
    palette: dict[str, str] = field(default_factory=dict)  # @theme: Tailwind v4 colors (the project's, then Tailwind's)
    body_font: str | None = None
    heading_font: str | None = None
    dark_selector: str | None = None
    files: list[Path] = field(default_factory=list)

    def read(self, path: Path, text: str) -> None:
        used = False
        for b in css_blocks(text, str(path)):
            parts = {p.strip() for p in b.selector.split(",")}
            in_dark_media = any(re.search(r"prefers-color-scheme\s*:\s*dark", a) for a in b.ancestors)
            variables = {k: v for k, v in b.decls.items() if k.startswith("--")}
            if b.selector.startswith("@theme"):
                _fill(self.palette, variables)
            elif parts & LIGHT_SELECTORS and in_dark_media and variables:
                _fill(self.dark, variables)
                self.dark_selector = self.dark_selector or DARK_MEDIA
                used = True
            elif parts & LIGHT_SELECTORS and variables:
                _fill(self.light, variables)
                used = True
            elif parts & DARK_SELECTORS and variables:
                _fill(self.dark, variables)
                self.dark_selector = self.dark_selector or sorted(parts & DARK_SELECTORS)[0]
                used = True
            if "font-family" in b.decls:
                if "body" in parts and not self.body_font:
                    self.body_font, used = b.decls["font-family"], True
                if "h1" in parts and not self.heading_font:
                    self.heading_font, used = b.decls["font-family"], True
        if used:
            self.files.append(path)


def _fill(target: dict[str, str], values: dict[str, str]) -> None:
    for k, v in values.items():
        target.setdefault(k, v)


def resolve(value: str, scopes: list[dict[str, str]], depth: int = 0) -> str | None:
    """Replace every var(--x, fallback) with its value. None if a variable can't be found."""
    if depth > 20:
        return None
    out, i = [], 0
    while (start := value.find("var(", i)) != -1:
        end = _close(value, start + 3)
        if end == -1:
            return None
        name, _, fallback = value[start + 4:end].partition(",")
        name = name.strip()
        found = next((s[name] for s in scopes if name in s), None)
        found = found if found is not None else (fallback.strip() or None)
        if found is None:
            return None
        sub = resolve(found, scopes, depth + 1)
        if sub is None:
            return None
        out.append(value[i:start] + sub)
        i = end + 1
    out.append(value[i:])
    return "".join(out).strip()


def _close(text: str, open_at: int) -> int:
    """Index of the bracket closing the one at `open_at`, or -1."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack: list[str] = []
    quote = ""
    for i in range(open_at, len(text)):
        ch = text[i]
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'`":
            quote = ch
        elif ch in pairs:
            stack.append(pairs[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
            if not stack:
                return i
    return -1


# ==== JS objects (Tailwind config, MUI theme) =====================================================================
def js_object(text: str, open_at: int) -> dict[str, Any]:
    """A JS object literal's `key: value` pairs. Values are strings (quotes removed) or nested dicts; anything else
    (arrays, references) is kept as its source text. Spreads and computed keys are skipped."""
    end = _close(text, open_at)
    if end == -1:
        raise BadInput("an object in a JS theme file is never closed.")
    body, result, i = text[open_at + 1:end], {}, 0
    body = re.sub(r"//[^\n]*|/\*.*?\*/", "", body, flags=re.S)
    while i < len(body):
        m = re.compile(r"\s*(?:([A-Za-z_$][\w$-]*)|\"([^\"]+)\"|'([^']+)')\s*:\s*").match(body, i)
        if not m:
            nxt = _next_comma(body, i)
            i = nxt + 1
            continue
        key = m.group(1) or m.group(2) or m.group(3)
        j = m.end()
        if j < len(body) and body[j] == "{":
            close = _close(body, j)
            if close == -1:
                raise BadInput("an object in a JS theme file is never closed.")
            result[key] = js_object(body, j)
            i = _next_comma(body, close + 1) + 1
        else:
            nxt = _next_comma(body, j)
            raw = body[j:nxt].strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'`":
                raw = raw[1:-1]
            result[key] = raw
            i = nxt + 1
    return result


def _next_comma(text: str, i: int) -> int:
    """Index of the next top-level comma from i, or len(text)."""
    while i < len(text):
        ch = text[i]
        if ch in "([{":
            close = _close(text, i)
            i = len(text) if close == -1 else close + 1
            continue
        if ch in "\"'`":
            close = text.find(ch, i + 1)
            i = len(text) if close == -1 else close + 1
            continue
        if ch == ",":
            return i
        i += 1
    return len(text)


def js_section(text: str, key: str) -> dict[str, Any]:
    """Every `key: { … }` object in a file, merged (theme.colors and theme.extend.colors)."""
    merged: dict[str, Any] = {}
    for m in re.finditer(rf"\b{key}\s*:\s*\{{", text):
        for k, v in js_object(text, m.end() - 1).items():
            merged.setdefault(k, v)
    return merged


def flatten(obj: dict[str, Any], prefix: str) -> dict[str, str]:
    """{"primary": {"DEFAULT": "x", "foreground": "y"}} → {"colors.primary": "x", "colors.primary.foreground": "y"}."""
    out: dict[str, str] = {}
    for k, v in obj.items():
        name = f"{prefix}.{k}"
        if isinstance(v, dict):
            if "DEFAULT" in v and isinstance(v["DEFAULT"], str):
                out[name] = v["DEFAULT"]
            out.update(flatten(v, name))
        else:
            out[name] = v
    return out


def font_text(raw: str) -> str:
    """['Inter', 'sans-serif'] or "Inter, sans-serif" → '"Inter", sans-serif' (quotes only where needed)."""
    names = re.findall(r"[\"']([^\"']+)[\"']", raw) if raw.lstrip().startswith("[") else raw.split(",")
    out = []
    for n in (n.strip().strip("\"'") for n in names if n.strip()):
        out.append(n if n in GENERIC_FONTS else f'"{n}"')
    return ", ".join(out)


GENERIC_FONTS = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-sans-serif", "ui-serif",
                 "ui-monospace", "ui-rounded", "-apple-system", "emoji", "math"}


# ==== the frontend ===============================================================================================
def walk(root: Path, exts: set[str]) -> list[Path]:
    files: list[Path] = []
    for top in SOURCE_DIRS:
        base = root / top
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.suffix in exts and p.is_file() and not SKIP_DIRS & set(p.relative_to(root).parts):
                files.append(p)
    return files


class Frontend:
    def __init__(self, root: Path):
        if not root.is_dir():
            raise BadInput(f"The frontend folder {root} doesn't exist.")
        self.root = root
        self.css = Css()
        self.js: dict[str, str] = {}  # colors.*, palette.*, fontFamily.*, borderRadius.*
        self.js_files: list[Path] = []
        code = walk(root, CODE_EXT)
        self.code = [(p, p.read_text(errors="ignore")) for p in code]

        css_files = sorted((p for p, _ in self.code if p.suffix == ".css"),
                           key=lambda p: (p.name not in GLOBAL_CSS_FIRST, len(p.parts), str(p)))
        texts = dict(self.code)
        for p in css_files:
            self.css.read(p, texts[p])
        tailwind_palette = root / "node_modules" / "tailwindcss" / "theme.css"
        if tailwind_palette.is_file():
            for b in css_blocks(tailwind_palette.read_text(errors="ignore"), str(tailwind_palette)):
                if b.selector.startswith("@theme"):
                    _fill(self.css.palette, {k: v for k, v in b.decls.items() if k.startswith("--")})

        for name in TAILWIND_CONFIGS:
            if (p := root / name).is_file():
                self._read_js(p, p.read_text(errors="ignore"), ("colors", "fontFamily", "borderRadius"))
        for p, text in self.code:
            if p.suffix != ".css" and "theme" in p.stem.lower() and re.search(r"\bpalette\s*:\s*\{", text):
                self._read_js(p, text, ("palette",))

    def _read_js(self, path: Path, text: str, keys: tuple[str, ...]) -> None:
        found = False
        for key in keys:
            if section := js_section(text, key):
                _fill(self.js, flatten(section, key))
                found = True
        if found:
            self.js_files.append(path)

    def empty(self) -> bool:
        return not (self.css.light or self.js)

    def scopes(self, mode: str) -> list[dict[str, str]]:
        base = [self.css.light, self.css.palette]
        return [self.css.dark, *base] if mode == "dark" else base

    def raw(self, mode: str, name: str) -> str | None:
        """A host name's value, with every var() replaced."""
        if name.startswith("--"):
            return resolve(f"var({name})", self.scopes(mode)) if name in self.css.light or name in self.css.dark else None
        value = self.js.get(name)
        return None if value is None else resolve(value, self.scopes(mode))

    def color(self, mode: str, name: str) -> Color | None:
        raw = self.raw(mode, name)
        return parse(raw) if raw else None

    # ---- how much each color is used ----------------------------------------------------------------------------
    def usage(self, names: list[str], hex_value: str) -> dict[str, int]:
        tokens = {t for n in names if (t := _class_token(n))}
        counts = {"classes": 0, "var()": 0, "typed hex": 0}
        hex6 = hex_value[1:7]
        for _, text in self.code:
            for t in tokens:
                counts["classes"] += len(re.findall(rf"(?<![\w-])(?:{CLASS_PREFIXES})-{re.escape(t)}(?![\w-])", text))
                counts["var()"] += len(re.findall(rf"var\(\s*--{re.escape(t)}\s*[,)]", text))
            typed = len(re.findall(rf"#{hex6}(?![0-9a-fA-F])", text, flags=re.I))
            defined = len(re.findall(rf"--[\w-]+\s*:\s*#{hex6}(?![0-9a-fA-F])", text, flags=re.I))  # the theme itself
            counts["typed hex"] += typed - defined
        return counts


def _class_token(name: str) -> str | None:
    if name.startswith("--"):
        return name[2:]
    if name.startswith("colors."):
        return name.split(".", 1)[1].replace(".", "-")
    return None


# ==== building the theme =========================================================================================
def choose_accent(fe: Frontend, notes: list[str]) -> str | None:
    """The brand-like name whose color is used most. Same color under several names counts once, all names together."""
    groups: dict[str, dict[str, Any]] = {}
    for name in ACCENT_CANDIDATES:
        if (c := fe.color("light", name)) is None:
            continue
        g = groups.setdefault(c.hex()[:7], {"color": c, "names": []})
        g["names"].append(name)
    if not groups:
        return None
    chromatic = {h: g for h, g in groups.items() if not g["color"].is_neutral()}
    pool = chromatic or groups
    scored = []
    for h, g in pool.items():
        counts = fe.usage(g["names"], h)
        scored.append((sum(counts.values()), any("primary" in n for n in g["names"]), h, g, counts))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    total, _, h, g, counts = scored[0]
    detail = ", ".join(f"{v} {k}" for k, v in counts.items() if v)
    notes.append(f"accent: {' / '.join(g['names'])} ({h}), used {total} times ({detail or 'no uses found'}).")
    for t, _, h2, g2, _ in scored[1:]:
        notes.append(f"accent: not chosen: {' / '.join(g2['names'])} ({h2}), used {t} times.")
    if not chromatic:
        notes.append("accent: every candidate is black, white or grey; using the most used one anyway.")
    skipped = [n for hx, gg in groups.items() if hx not in pool for n in gg["names"]]
    if skipped:
        notes.append(f"accent: not considered (black, white or grey): {', '.join(skipped)}.")
    return g["names"][0]


def build_mode(fe: Frontend, mode: str, accent_name: str, notes: list[str]) -> dict[str, str]:
    label = mode
    found: dict[str, Color] = {}
    origin: dict[str, str] = {}
    if (c := fe.color(mode, accent_name)) is not None:
        found["accent"], origin["accent"] = c, accent_name
    a = accent_name.rsplit(".main", 1)[0] if accent_name.startswith("palette.") else accent_name
    for key, names in NAMES.items():
        for name in names:
            name = name.format(a=a)
            if (c := fe.color(mode, name)) is not None:
                found[key], origin[key] = c, name
                break

    missing = [k for k in REQUIRED if k not in found]
    if missing:
        raise NoTheme(f"No {', '.join(missing)} color found{' for dark mode' if mode == 'dark' else ''}. "
                      "Define --primary, --background and --foreground in the frontend's global CSS "
                      "(Step 1b of docs/theme-installation.md), then run the scan again.")

    bg, fg, accent = found["background"], found["foreground"], found["accent"]
    white = Color(1, 1, 1)
    derived = {
        "on_accent": lambda: readable_on(accent),
        "accent_hover": lambda: accent.darker(0.15),
        "accent_soft": lambda: accent.mix(white, 0.4),
        "header": lambda: accent.with_lightness(0.2),
        "on_header": lambda: readable_on(found["header"]),
        "surface": lambda: bg,
        "border": lambda: Color(fg.r, fg.g, fg.b, 0.12).over(bg),
        "muted": lambda: Color(fg.r, fg.g, fg.b, 0.65).over(bg),
    }
    worked_out = []
    for key in ORDER:
        if key not in found:
            found[key] = derived[key]()
            worked_out.append(key)
    if worked_out:
        notes.append(f"{label}: worked out from the others: {', '.join(worked_out)}.")

    # Text colors move until they read; brand colors used as text are only reported.
    solid = {k: (v.over(bg) if v.a < 0.999 else v) for k, v in found.items()}
    for text, background in (("on_accent", "accent"), ("on_header", "header"), ("foreground", "background"),
                             ("foreground", "surface"), ("muted", "background"), ("muted", "surface")):
        before = contrast(found[text], solid[background])
        if before >= 4.5:
            continue
        fixed = fix_contrast(found[text], solid[background])
        if fixed is None:
            notes.append(f"{label}: {text} on {background} is {before:.1f}:1 (under 4.5) and can't reach 4.5 without "
                         f"flipping light/dark. Left as is; change {background} in the frontend if it matters.")
        else:
            found[text] = fixed
            notes.append(f"{label}: {text} on {background} was {before:.1f}:1, changed to {fixed.hex()} "
                         f"({contrast(fixed, solid[background]):.1f}:1).")
    for text, background in (("accent", "background"), ("accent_soft", "header")):
        ratio = contrast(found[text], solid[background])
        if ratio < 4.5:
            notes.append(f"{label}: {text} as text on {background} is {ratio:.1f}:1 (under 4.5). Left as is: it's a "
                         "brand color, fine for buttons and large text.")

    taken = ", ".join(f"{k} ← {origin[k]}" for k in ORDER if k in origin)
    notes.append(f"{label}: from the frontend: {taken}.")
    return {k: found[k].hex() for k in ORDER}


def _dotted_get(data: dict[str, Any], key: str) -> Any:
    cur: Any = data
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _dotted_set(data: dict[str, Any], key: str, value: Any) -> None:
    *path, last = key.split(".")
    cur = data
    for part in path:
        cur = cur.setdefault(part, {})
    cur[last] = value


def read_theme_file(path: Path) -> dict[str, Any]:
    """THEME.md's front matter. Raises BadInput when it's broken."""
    return read_theme_text(path.read_text(), str(path))


def read_theme_text(text: str, path: str) -> dict[str, Any]:
    m = re.match(r"---\s*\n(.*?)\n---\s*(\n|$)", text, flags=re.S)
    if not m:
        raise BadInput(f"{path} has no front matter (--- … ---).")
    try:
        data = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        raise BadInput(f"{path}: the front matter isn't valid YAML ({e}).") from e
    if not isinstance(data, dict):
        raise BadInput(f"{path}: the front matter isn't a YAML mapping.")
    return data


def scan(frontend: Path, agent_dir: Path, *, force: bool = False, shown_as: str | None = None,
         today: date | None = None) -> Result:
    """Build THEME.md for `agent_dir` from the frontend. Writes nothing: the caller writes `result.text`."""
    if not agent_dir.is_dir():
        raise BadInput(f"The agent folder {agent_dir} doesn't exist. Check KOHDA_AGENT_DIR or --agent-dir.")
    fe = Frontend(frontend)
    if fe.empty():
        raise NoTheme(f"No theme found in {frontend}: no CSS variables in :root, no Tailwind colors and no theme "
                      "palette. Define one first (Step 1b of docs/theme-installation.md), then run the scan again.")
    notes: list[str] = []
    accent = choose_accent(fe, notes)
    if accent is None:
        raise NoTheme("No brand color found (--primary or similar). Define --primary, --background and --foreground "
                      "in the frontend's global CSS (Step 1b of docs/theme-installation.md), then run the scan again.")

    shown = Path(shown_as or str(frontend))
    data: dict[str, Any] = {
        "source": [str(shown / p.relative_to(frontend)) for p in fe.css.files + fe.js_files],
        "generated": (today or date.today()).isoformat(),
        "light": build_mode(fe, "light", accent, notes),
    }
    if fe.css.dark:
        data["dark"] = build_mode(fe, "dark", accent, notes)
        if data["dark"] == data["light"]:
            del data["dark"]
    radius = fe.raw("light", "--radius") or fe.raw("light", "borderRadius.lg")
    if radius:
        data["radius"] = radius
    body = fe.raw("light", "--font-body") or (fe.css.body_font and resolve(fe.css.body_font, fe.scopes("light"))) \
        or fe.raw("light", "fontFamily.sans")
    if body:
        data["font"] = font_text(body)
    heading = fe.raw("light", "--font-heading") or (fe.css.heading_font and resolve(fe.css.heading_font, fe.scopes("light"))) \
        or fe.raw("light", "fontFamily.heading") or fe.raw("light", "fontFamily.display")
    if heading:
        data["font_heading"] = font_text(heading)
    if "dark" in data:
        data["dark_selector"] = fe.css.dark_selector or ".dark"

    target = agent_dir / THEME_FILE
    locked: list[str] = []
    if target.is_file():
        old = read_theme_file(target)
        locked = [str(k) for k in (old.get("locked") or [])]
        for key in locked:
            value = _dotted_get(old, key)
            if value is None:
                notes.append(f"locked: {key} isn't set in the old THEME.md; ignored.")
            elif force:
                notes.append(f"locked: {key} overwritten (--force); it was {value}.")
            else:
                _dotted_set(data, key, value)
                notes.append(f"locked: {key} kept as {value}.")
    data["locked"] = locked
    return Result(target, data, notes, render(data, notes))


def render(data: dict[str, Any], notes: list[str]) -> str:
    front = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120, default_flow_style=False)
    lines = "\n".join(f"- {n}" for n in notes) or "- Nothing to note."
    return (f"---\n{front}---\n## Notes\n\nWritten by `uv run kohda-theme scan`. Edit values by hand and add their "
            f"keys to `locked` to keep them on the next scan.\n\n{lines}\n")
