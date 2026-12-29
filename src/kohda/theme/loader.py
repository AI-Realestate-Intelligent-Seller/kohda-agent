"""THEME.md at startup: read once, checked strictly, served by GET /theme (api/routes/system.py).

Every value ends up inside a <style> element in the app (the chat panel's theme), so nothing loose gets through:
colors are hex only, the radius a plain length, fonts a plain font list and the dark selector one of the known ones.
A broken THEME.md stops Kohda from starting, like a broken AGENT.md. No THEME.md: the panel keeps its own look.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from kohda.theme.scan import (
    DARK_MEDIA,
    DARK_SELECTORS,
    ORDER,
    THEME_FILE,
    ThemeError,
    read_theme_file,
)

log = logging.getLogger("kohda")

HEX = re.compile(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?")
LENGTH = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:rem|px|em)")
FONT = re.compile(r"[\w\s\"',.-]{1,200}")


@lru_cache
def load_theme(folder: Path | None = None) -> dict[str, Any] | None:
    """The theme for GET /theme, or None without a THEME.md. Raises ValueError when the file is broken."""
    if folder is None:
        from kohda.core.config import settings

        folder = settings().agent_path
    path = folder / THEME_FILE
    if not path.is_file():
        return None
    try:
        data = read_theme_file(path)
    except ThemeError as e:
        raise ValueError(str(e)) from e
    return theme_from(data, str(path))


def theme_from(data: dict[str, Any], where: str) -> dict[str, Any]:
    """The front matter, checked. Also for a THEME.md an app sent (projects/app_pack.py)."""
    theme: dict[str, Any] = {"light": _colors(data.get("light"), f"{where}: light"), "dark": None, "radius": None,
                             "font": None, "font_heading": None, "dark_selector": None}
    if data.get("dark") is not None:
        theme["dark"] = _colors(data["dark"], f"{where}: dark")
        selector = data.get("dark_selector", ".dark")
        if selector not in DARK_SELECTORS and selector != DARK_MEDIA:
            known = ", ".join(sorted(DARK_SELECTORS | {DARK_MEDIA}))
            raise ValueError(f"{where}: dark_selector {selector!r} isn't one Kohda knows ({known}).")
        theme["dark_selector"] = selector
    for key, pattern, what in (("radius", LENGTH, "a length like 0.625rem"), ("font", FONT, "a font list"),
                               ("font_heading", FONT, "a font list")):
        value = data.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not pattern.fullmatch(value.strip()):
            raise ValueError(f"{where}: {key} must be {what}, not {value!r}.")
        theme[key] = value.strip()
    return theme


def _colors(block: Any, where: str) -> dict[str, str]:
    if not isinstance(block, dict):
        raise ValueError(f"{where} is missing. Run `uv run kohda-theme scan` again.")
    unknown = sorted(set(block) - set(ORDER))
    if unknown:
        raise ValueError(f"{where}: unknown colors {', '.join(map(str, unknown))} (allowed: {', '.join(ORDER)}).")
    missing = [k for k in ORDER if k not in block]
    if missing:
        raise ValueError(f"{where}: missing {', '.join(missing)}. Run `uv run kohda-theme scan` again to fill them in.")
    out = {}
    for key in ORDER:
        value = block[key]
        if not isinstance(value, str) or not HEX.fullmatch(value):
            raise ValueError(f"{where}: {key} must be a hex color like #9C7434, not {value!r}.")
        out[key] = value.upper()
    return out


def describe(theme: dict[str, Any] | None) -> str:
    if theme is None:
        return "default look (no THEME.md)"
    return f"THEME.md (accent {theme['light']['accent']}{', dark mode' if theme['dark'] else ''})"
