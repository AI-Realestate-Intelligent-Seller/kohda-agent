"""CSS colors for the theme scan: read any common format, convert, mix and check contrast.

Colors are sRGB floats (0..1) with alpha. OKLCH (Björn Ottosson's Oklab) is used for lightness changes and mixes,
so "15% darker" looks 15% darker whatever the hue.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

NAMED = {"white": "#ffffff", "black": "#000000", "transparent": "#00000000"}
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?"


@dataclass(frozen=True)
class Color:
    r: float
    g: float
    b: float
    a: float = 1.0

    # ---- output -------------------------------------------------------------------------------------------------
    def hex(self) -> str:
        parts = [self.r, self.g, self.b] + ([self.a] if self.a < 0.999 else [])
        return "#" + "".join(f"{round(_clip(p) * 255):02X}" for p in parts)

    # ---- OKLCH --------------------------------------------------------------------------------------------------
    def oklch(self) -> tuple[float, float, float]:
        r, g, b = (_to_linear(c) for c in (self.r, self.g, self.b))
        l_ = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
        m_ = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
        s_ = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
        L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
        A = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
        B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
        return L, math.hypot(A, B), math.degrees(math.atan2(B, A)) % 360

    @staticmethod
    def from_oklch(L: float, C: float, H: float, a: float = 1.0) -> Color:
        """Out-of-gamut colors keep their lightness and hue and lose chroma until they fit in sRGB."""
        rgb = _oklch_linear(L, C, H)
        if not _in_gamut(rgb):
            lo, hi = 0.0, C
            for _ in range(24):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if _in_gamut(_oklch_linear(L, mid, H)) else (lo, mid)
            rgb = _oklch_linear(L, lo, H)
        return Color(*(_clip(_from_linear(c)) for c in rgb), a)

    def with_lightness(self, L: float) -> Color:
        _, C, H = self.oklch()
        return Color.from_oklch(max(0.0, min(1.0, L)), C, H, self.a)

    def darker(self, amount: float) -> Color:
        """`amount` 0.15 = lightness down by 15% of itself."""
        return self.with_lightness(self.oklch()[0] * (1 - amount))

    def mix(self, other: Color, weight: float) -> Color:
        """`weight` of self mixed into `other`, in Oklab (0.4 = 40% self, 60% other)."""
        def lab(c: Color) -> tuple[float, float, float]:
            L, C, H = c.oklch()
            return L, C * math.cos(math.radians(H)), C * math.sin(math.radians(H))

        (L1, A1, B1), (L2, A2, B2) = lab(self), lab(other)
        L, A, B = (x * weight + y * (1 - weight) for x, y in ((L1, L2), (A1, A2), (B1, B2)))
        return Color.from_oklch(L, math.hypot(A, B), math.degrees(math.atan2(B, A)) % 360)

    def over(self, background: Color) -> Color:
        """This color drawn on top of an opaque background."""
        a = self.a
        return Color(*(x * a + y * (1 - a) for x, y in ((self.r, background.r), (self.g, background.g), (self.b, background.b))))

    # ---- contrast -----------------------------------------------------------------------------------------------
    def luminance(self) -> float:
        r, g, b = (_to_linear(c) for c in (self.r, self.g, self.b))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def is_neutral(self) -> bool:
        """Black, white or grey: not a brand accent."""
        L, C, _ = self.oklch()
        return C < 0.04 or L > 0.95 or L < 0.2


def contrast(text: Color, background: Color) -> float:
    """WCAG contrast ratio, 1..21. A see-through text color is drawn on the background first."""
    t = text.over(background) if text.a < 0.999 else text
    hi, lo = sorted((t.luminance(), background.luminance()), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def readable_on(background: Color) -> Color:
    """Black or white, whichever reads better on the background."""
    black, white = Color(0, 0, 0), Color(1, 1, 1)
    return white if contrast(white, background) >= contrast(black, background) else black


def fix_contrast(text: Color, background: Color, minimum: float = 4.5) -> Color | None:
    """Move the text's lightness further from the background, on the side it's already on (light text gets lighter,
    dark text darker), until the pair reaches `minimum`. None if that side can't reach it: the text is never flipped
    from light to dark or back, since that would change the design."""
    if contrast(text, background) >= minimum:
        return text
    L = text.oklch()[0]
    step = 0.01 if L >= background.oklch()[0] else -0.01
    while 0 <= L + step <= 1:
        L += step
        fixed = text.with_lightness(L)
        if contrast(fixed, background) >= minimum:
            return fixed
    return None


# ---- parsing ------------------------------------------------------------------------------------------------------
def parse(value: str) -> Color | None:
    """Hex, rgb(), hsl(), bare hsl numbers ("222 47% 11%"), oklch() or white/black/transparent. None if unreadable."""
    v = value.strip().lower()
    v = NAMED.get(v, v)
    if m := re.fullmatch(r"#([0-9a-f]{3,8})", v):
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) not in (6, 8):
            return None
        parts = [int(h[i:i + 2], 16) / 255 for i in range(0, len(h), 2)]
        return Color(*parts)
    if m := re.fullmatch(r"(rgba?|hsla?|oklch)\((.*)\)", v):
        fn, args = m.group(1), _args(m.group(2))
    elif re.fullmatch(rf"{NUMBER}(deg)?\s+{NUMBER}%\s+{NUMBER}%(\s*/\s*{NUMBER}%?)?", v):
        fn, args = "hsl", _args(v)  # shadcn v3 style: the numbers without hsl()
    else:
        return None
    if args is None or len(args) not in (3, 4):
        return None
    alpha = _unit(args[3], 1) if len(args) == 4 else 1.0
    try:
        if fn.startswith("rgb"):
            r, g, b = (_unit(a, 255) for a in args[:3])
            return Color(_clip(r), _clip(g), _clip(b), _clip(alpha))
        if fn.startswith("hsl"):
            h = float(args[0].removesuffix("deg"))
            s, l = (_unit(a, 100) for a in args[1:3])
            return Color(*_hsl(h, s, l), _clip(alpha))
        L = _unit(args[0], 1)
        C = float(args[1][:-1]) / 100 * 0.4 if args[1].endswith("%") else float(args[1])
        H = 0.0 if args[2] == "none" else float(args[2].removesuffix("deg"))
        return Color.from_oklch(L, C, H, _clip(alpha))
    except ValueError:
        return None


def _args(text: str) -> list[str] | None:
    text = text.replace(",", " ").replace("/", " / ")
    parts = text.split()
    if "/" in parts:
        i = parts.index("/")
        parts = parts[:i] + parts[i + 1:]
    return parts or None


def _unit(token: str, scale: float) -> float:
    """"50%" → 0.5; otherwise the number divided by `scale` (255 for rgb, 1 for alpha and oklch lightness)."""
    if token.endswith("%"):
        return float(token[:-1]) / 100
    return float(token) / scale


def _hsl(h: float, s: float, l: float) -> tuple[float, float, float]:
    def f(n: float) -> float:
        k = (n + h / 30) % 12
        return l - s * min(l, 1 - l) * max(-1, min(k - 3, 9 - k, 1))

    return f(0), f(8), f(4)


def _oklch_linear(L: float, C: float, H: float) -> tuple[float, float, float]:
    A, B = C * math.cos(math.radians(H)), C * math.sin(math.radians(H))
    l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3
    m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3
    s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def _in_gamut(rgb: tuple[float, float, float]) -> bool:
    return all(-1e-4 <= c <= 1 + 1e-4 for c in rgb)


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c: float) -> float:
    c = max(0.0, c)
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))
