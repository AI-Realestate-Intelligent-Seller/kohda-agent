# Theme installation

> **Status: built.** Code: `kohda/src/kohda/theme/` (scan, loader), `GET /theme` in `api/routes/system.py`, the Node
> proxy `GET /api/v1/assistant/theme`, and the panel side in `frontend/src/lib/kohdaTheme.ts`. Tests: `kohda/tests/theme/`
> and `frontend/scripts/kohda-theme.test.ts`.

The Kohda chat panel takes its colors from the app it's installed in. The app's theme is copied into the agent's own
folder as `THEME.md`, next to `AGENT.md` and `skills/`. Like those files, it's part of the agent: it says how Kohda
looks in that app.

```
frontend/src/index.css ──scan──▶ kohda/agents/<agent-name>/THEME.md ──GET /theme──▶ chat panel colors
   (the app's theme)      (run in kohda/)      (the agent's theme)            (Kohda restyles itself)
```

The steps:

1. Make sure the frontend defines its theme in one place. Add it if it doesn't.
2. Run the scan from `kohda/`. It writes `agents/<agent-name>/THEME.md`.
3. Review `THEME.md`.
4. Restart Kohda and check the panel.

Without a `THEME.md`, the panel keeps Kohda's own warm brown look.

## Before you start

- Kohda is set up in the project and runs (see [configuration-and-deploy.md](configuration-and-deploy.md)).
- `KOHDA_AGENT_DIR` points at the agent folder (default `agents/spacematch`). `THEME.md` is written there.
- The frontend is a React app. You know its path from `kohda/`, usually `../frontend`.

## Step 1: Make sure the frontend has a theme

The scan copies colors that are defined once, with names. It doesn't guess from colors typed straight into components.

### 1a. Check

Open the frontend's global CSS file (`src/index.css`, `src/globals.css` or `app/globals.css`) and look for a `:root`
block with these variables:

| Variable | Needed | What it is |
|---|---|---|
| `--primary` | **yes** | The brand color: buttons, links, highlights |
| `--background` | **yes** | Page background |
| `--foreground` | **yes** | Main text |
| `--primary-foreground` | recommended | Text on `--primary` |
| `--card` | recommended | Cards and panels |
| `--border` | recommended | Lines and dividers |
| `--muted-foreground` | recommended | Secondary text |
| `--radius` | recommended | Corner rounding |
| `--primary-hover` | optional | Darker brand color, for hover and pressed states |
| `--primary-soft` | optional | Lighter brand color, for accents on dark panels |
| `--header` | optional | Dark panels and dark buttons (Kohda's header and launcher) |
| `--header-foreground` | optional | Text on `--header` |
| `--font-body` | optional | Body font stack |
| `--font-heading` | optional | Heading font stack |

If the app has a dark mode, the same names go in a `.dark { … }` block (or `[data-theme="dark"]`).

The scan also accepts a Tailwind config (`theme.extend.colors.primary`, …) or a theme object (`createTheme({ palette
})`) when there's no `:root` block. A `:root` block is still the most reliable.

If all three **needed** variables are there, go to Step 2.

### 1b. Add what's missing

1. **Find the colors the app actually uses.** The most repeated colors in the frontend's source are a good start:

   ```bash
   # run in the frontend folder: typed-in Tailwind colors, most used first
   grep -rhoE "\[#[0-9a-fA-F]{6}\]" src | sort | uniq -c | sort -rn | head -10
   ```

2. **Name them in `:root`** in the global CSS file, using the names above:

   ```css
   :root {
     --primary: #9C7434;
     --primary-foreground: #FFFFFF;
     --primary-hover: #7a5a26;
     --primary-soft: #D9BC8C;
     --header: #0A0A0A;
     --header-foreground: #FFFFFF;
     --background: #F7F5F1;
     --foreground: #3A3833;
     --card: #FFFFFF;
     --border: #E6E1D8;
     --muted-foreground: #4F4B44;
     --radius: 0.625rem;
     --font-body: "Mada", system-ui, sans-serif;
     --font-heading: "Playfair Display", Georgia, serif;
   }
   ```

3. **With Tailwind v4,** also add the colors to `@theme inline`, so classes like `bg-primary-hover` work in the app:

   ```css
   @theme inline {
     --color-primary-hover: var(--primary-hover);
     --color-primary-soft: var(--primary-soft);
     --color-header: var(--header);
     --color-header-foreground: var(--header-foreground);
   }
   ```

4. **Point existing rules at the variables** where it's free to do so, for example
   `body { font-family: var(--font-body); }`. Don't rewrite every component: the scan only needs the definitions.
5. **Build the frontend** and check that nothing looks different. Adding variables should change nothing on screen.
6. Commit, then go to Step 2.

## Step 2: Run the scan

From the `kohda/` folder:

```bash
cd kohda
uv run kohda-theme scan --frontend ../frontend
```

Try it with `--dry-run` first. That prints the `THEME.md` it would write and changes nothing.

| Option | Default | Meaning |
|---|---|---|
| `--frontend PATH` | required | The frontend folder, relative to `kohda/` |
| `--agent-dir PATH` | `KOHDA_AGENT_DIR` | The agent folder to write `THEME.md` into |
| `--dry-run` | off | Print `THEME.md` and change nothing |
| `--force` | off | Overwrite values listed in `locked` too |

| Exit code | Meaning |
|---|---|
| `0` | `THEME.md` written (or printed, with `--dry-run`) |
| `1` | No theme found, or `--primary`, `--background` or `--foreground` is missing. Do Step 1b |
| `2` | Bad option, the folder doesn't exist, or a theme file couldn't be parsed |

### What it reads

In this order. Values from earlier sources win:

1. CSS variables in global CSS files under `src/` and `app/`: `:root` for light, `.dark` or `[data-theme="dark"]` for
   dark.
2. The Tailwind config, `tailwind.config.{js,ts,cjs,mjs}`.
3. A theme object in `theme.{ts,js}` and similar files.

It skips `node_modules/`, `dist/` and `build/`. A variable that points at another (`var(--color-white)`) is followed to
its value, including Tailwind's built-in palette.

### How host names become Kohda colors

| Kohda color | Used in the panel for | Host names (first found wins) |
|---|---|---|
| `accent` | buttons, links, highlights | the most used brand color (next section) |
| `on_accent` | text on the accent | `<accent>-foreground`, `palette.<x>.contrastText`, `--primary-foreground` |
| `accent_hover` | hover and pressed states | `<accent>-hover`, `palette.<x>.dark`, `--primary-hover` |
| `accent_soft` | accents on the dark header | `<accent>-soft`, `palette.<x>.light`, `--primary-soft` |
| `header` | panel header and launcher button | `--header` |
| `on_header` | text on the header | `--header-foreground` |
| `background` | panel background | `--background`, `palette.background.default` |
| `foreground` | main text | `--foreground`, `palette.text.primary` |
| `surface` | message bubbles, cards | `--card`, `--popover`, `colors.card`, `palette.background.paper` |
| `border` | lines, dividers | `--border`, `--input`, `palette.divider` |
| `muted` | secondary text | `--muted-foreground`, `palette.text.secondary` |
| `radius` | corner rounding | `--radius`, `borderRadius.lg` |
| `font` | text | `--font-body`, the `body` `font-family`, `fontFamily.sans` |
| `font_heading` | panel title | `--font-heading`, the `h1` `font-family`, `fontFamily.heading` |

`<accent>` is the chosen accent's own name: if `--brand` wins, `--brand-foreground` and `--brand-hover` are looked for
first. In dark mode each name is read from the dark block. A name the dark block doesn't set keeps its light value, as
CSS would.

When an optional color is missing, the scan works it out from the others and writes the result into `THEME.md`, so
the panel never has to:

| Missing | Worked out as |
|---|---|
| `on_accent`, `on_header` | black or white, whichever reads better |
| `accent_hover` | `accent`, 15% darker |
| `accent_soft` | `accent` mixed 40% into white |
| `header` | `accent` at 20% lightness (almost black, with a hint of the brand) |
| `surface` | `background` |
| `border` | `foreground` at 12% |
| `muted` | `foreground` at 65% |

### When there are several candidates for the accent

Some apps define more than one brand-like color. The candidates are `--primary`, `--brand`, `--brand-primary`,
`--accent-color`, `--accent`, `--secondary`, the same names under Tailwind's `colors`, and MUI's
`palette.primary.main` and `palette.secondary.main`. Names with the same color count as one candidate. The scan picks
**the one used most in the frontend**. It counts across `src/`, `app/` and `styles/` (`.ts`, `.tsx`, `.js`, `.jsx`,
`.css`):

- Tailwind classes that use the name: `bg-primary`, `text-primary`, `ring-primary`, `border-primary`, …
- `var(--name)` references
- the same color typed directly, as hex or in arbitrary values (`text-[#9C7434]`). The theme's own definitions
  (`--primary: #9C7434`) don't count.

Near-black, near-white and grey colors aren't candidates: they're text, background or `header` colors, not an accent.
The color with the highest count wins. If counts are tied, the one named `primary` wins. The counts go into the notes in
`THEME.md`, so you can see why it chose that color.

### Formats and contrast

Hex, `rgb()`, `hsl()`, bare `222 47% 11%` hsl numbers, `oklch()` and Tailwind palette names are all turned into hex.
Then the text colors are checked for at least 4.5:1 contrast (WCAG AA): `on_accent` on `accent`, `on_header` on
`header`, and `foreground` and `muted` on `background` and `surface`. If a pair fails, the text moves further from its
background in the direction it already leans: light text gets lighter, dark text gets darker. It never flips from light
to dark, since that would change the design. If it can't reach 4.5:1 that way, it's left as it is and the notes say so.

The accent and the soft accent are brand colors, so they're never changed. If they're too faint to use as text on the
background or header, the notes say so.

## Step 3: Review THEME.md

It's written to `kohda/agents/<agent-name>/THEME.md`:

```
kohda/agents/spacematch/
  AGENT.md
  THEME.md     ← new: how Kohda looks in this app
  skills/
  scripts/
```

Example (the Hub):

```markdown
---
source:
  - ../frontend/src/index.css
generated: '2026-12-21'
light:
  accent: "#9C7434"
  on_accent: "#FFFFFF"
  accent_hover: "#7A5A26"
  accent_soft: "#D9BC8C"
  header: "#0A0A0A"
  on_header: "#FFFFFF"
  background: "#F7F5F1"
  foreground: "#3A3833"
  surface: "#FFFFFF"
  border: "#E6E1D8"
  muted: "#4F4B44"
dark:
  accent: "#FFFFFF"          # the .dark block sets --primary to var(--color-white)
  # … the rest of the dark colors
radius: 0.625rem
font: '"Mada", system-ui, sans-serif'
font_heading: '"Playfair Display", "Georgia", serif'
dark_selector: .dark
locked: []
---
## Notes

- accent: --primary (#9C7434), used 685 times (74 classes, 1 var(), 610 typed hex).
- accent: not considered (black, white or grey): --accent, --secondary.
- light: on_accent on accent is 4.2:1 (under 4.5) and can't reach 4.5 without flipping light/dark. Left as is; …
- light: accent as text on background is 3.9:1 (under 4.5). Left as is: it's a brand color, …
- light: from the frontend: accent ← --primary, on_accent ← --primary-foreground, …
```

| Key | Meaning |
|---|---|
| `source` | The files the values came from |
| `light`, `dark` | The colors. Without `dark`, the panel uses `light` in both modes |
| `radius`, `font`, `font_heading` | Corner rounding and fonts |
| `dark_selector` | What turns on dark mode in the host. The panel watches for it |
| `locked` | Keys you edited by hand, such as `light.accent`. A new scan keeps them unless you pass `--force` |

Edit anything by hand. If you want an edit to survive the next scan, add its key to `locked`. Commit `THEME.md` with the
rest of the agent folder.

## Step 4: Restart Kohda and check

1. Restart Kohda. It reads `THEME.md` once at startup, like `AGENT.md`. A broken `THEME.md` stops Kohda from starting
   and names the problem.
2. Check `GET /theme` (through the Node proxy: `/api/v1/assistant/theme`). It returns the colors as JSON, or `null`
   without a `THEME.md`.
3. Open the app and the Kohda panel. Compare the panel's header, buttons and bubbles with the app's own.

### How the panel uses it

When someone signs in, the panel fetches the theme once (`frontend/src/lib/kohdaTheme.ts`) and adds one
`<style id="kohda-theme">` element to the page. That element sets the panel's `--kohda-*` variables from the theme.
Every brand color in `assistant-panel.css` is one of those variables, and each falls back to Kohda's own color. So:

- **With a theme:** the panel takes the app's colors. Shades the theme doesn't name (the light tint behind highlights,
  the header glow, shadows) are mixed from the theme's colors with CSS `color-mix()`.
- **Without a theme**, with Jarvis, or if Kohda can't be reached: no element is added, and the panel looks exactly as
  it did before theming existed.
- **Dark mode:** the dark colors apply under `dark_selector` (for example `.dark` on `<html>`), so they switch the
  moment the app switches, with no reload.
- **What stays the same:** red for stop, delete and errors, and the avatar's face, skin and hair.
- **Fonts and rounding:** `font` becomes the panel's font. `radius` sets the panel's corners to twice the app's
  radius.

The panel checks every value again before using it (hex colors, a plain length, a plain font list, a known dark
selector). If anything looks wrong, it ignores the whole theme and keeps its own look.

## When the frontend's theme changes

Change the variables in the frontend, run Step 2 again and restart Kohda. Values in `locked` stay the same.

## The Hub (this repository)

**Step 1 is done.** The Hub frontend (`frontend/src/index.css`) already had `--primary`, `--background`,
`--foreground`, `--card`, `--border`, `--muted-foreground` and `--radius`. It lacked names for three brand colors that
components type in directly. Those were added to `:root` and `@theme inline` on 2026-12-21, with nothing changing on
screen:

| Added | Value | Typed in the code (Tailwind arbitrary values, 2026-12-21) |
|---|---|---|
| `--primary-hover` | `#7a5a26` | 40 times, as hover/pressed text |
| `--primary-soft` | `#D9BC8C` | 200 times, mostly gold text on dark panels |
| `--header`, `--header-foreground` | `#0A0A0A`, `#FFFFFF` | 416 times, mostly dark backgrounds |
| `--font-body`, `--font-heading` | Mada, Playfair Display | `body` and `h1` now use them |

**Light only, for now.** The Hub starts in light mode (`ThemeProvider defaultTheme="light"`). Only the old Viktor
embed bridge switches on `.dark`, and in that block `--primary` is white while components still type in the gold. So
check the light theme on the Hub. Don't treat the dark values as correct until the Hub's dark mode is finished.

**Run it:**

```bash
cd kohda
uv run kohda-theme scan --frontend ../frontend --dry-run   # check the output
uv run kohda-theme scan --frontend ../frontend             # writes agents/spacematch/THEME.md
uv run pytest tests/theme                                  # includes a check against the Hub frontend
```

**Check:**

- The light colors match the example in Step 3.
- The panel's header is `#0A0A0A` with white text, its buttons and links are `#9C7434`, and it uses the Mada font.
- Delete `THEME.md`, restart, and check that the panel goes back to its default brown look.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Exit code `1` | No theme found, or a needed variable is missing | Step 1b |
| Wrong accent chosen | Another color is used more | Set `light.accent` by hand and add it to `locked` |
| Panel didn't change | Kohda wasn't restarted, `KOHDA_AGENT_DIR` points at another folder, or Kohda isn't on (`KOHDA_URL` unset: Jarvis has no theme) | Restart. Check the folder and `GET /api/v1/assistant/theme` |
| Dark mode doesn't switch | The host uses another selector | Set `dark_selector` in `THEME.md` |
| Text hard to read | A contrast fix you didn't want, or a hand edit | Read the notes. Fix the value and lock it |
