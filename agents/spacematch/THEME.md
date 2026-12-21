---
source:
- ../frontend/src/index.css
generated: '2026-12-21'
light:
  accent: '#9C7434'
  on_accent: '#FFFFFF'
  accent_hover: '#7A5A26'
  accent_soft: '#D9BC8C'
  header: '#0A0A0A'
  on_header: '#FFFFFF'
  background: '#F7F5F1'
  foreground: '#3A3833'
  surface: '#FFFFFF'
  border: '#E6E1D8'
  muted: '#4F4B44'
dark:
  accent: '#FFFFFF'
  on_accent: '#0F172B'
  accent_hover: '#7A5A26'
  accent_soft: '#D9BC8C'
  header: '#0A0A0A'
  on_header: '#FFFFFF'
  background: '#040609'
  foreground: '#ECEFF2'
  surface: '#0B0D12'
  border: '#FFFFFF1A'
  muted: '#7D8086'
radius: 0.625rem
font: '"Mada", system-ui, sans-serif'
font_heading: '"Playfair Display", "Georgia", serif'
dark_selector: .dark
locked: []
---
## Notes

Written by `uv run kohda-theme scan`. Edit values by hand and add their keys to `locked` to keep them on the next scan.

- accent: --primary (#9C7434), used 685 times (74 classes, 1 var(), 610 typed hex).
- accent: not considered (black, white or grey): --accent, --secondary.
- light: on_accent on accent is 4.2:1 (under 4.5) and can't reach 4.5 without flipping light/dark. Left as is; change accent in the frontend if it matters.
- light: accent as text on background is 3.9:1 (under 4.5). Left as is: it's a brand color, fine for buttons and large text.
- light: from the frontend: accent ← --primary, on_accent ← --primary-foreground, accent_hover ← --primary-hover, accent_soft ← --primary-soft, header ← --header, on_header ← --header-foreground, background ← --background, foreground ← --foreground, surface ← --card, border ← --border, muted ← --muted-foreground.
- dark: from the frontend: accent ← --primary, on_accent ← --primary-foreground, accent_hover ← --primary-hover, accent_soft ← --primary-soft, header ← --header, on_header ← --header-foreground, background ← --background, foreground ← --foreground, surface ← --card, border ← --border, muted ← --muted-foreground.
