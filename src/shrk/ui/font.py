"""A chunky pixel font for the wordmark, drawn to match the pixel mascot.

scale=2: each pixel is a full "██" cell, with a 3D drop shadow (7 rows tall).
scale=1: half-block pixels, two rows per line (4 rows tall), for small terminals.
"""

from __future__ import annotations

from rich.style import Style
from rich.text import Text

GLYPHS: dict[str, list[str]] = {
    "S": [
        ".####.",
        "##..##",
        "##....",
        ".####.",
        "....##",
        "##..##",
        ".####.",
    ],
    "H": [
        "##..##",
        "##..##",
        "##..##",
        "######",
        "##..##",
        "##..##",
        "##..##",
    ],
    "R": [
        "#####.",
        "##..##",
        "##..##",
        "#####.",
        "##.##.",
        "##..##",
        "##..##",
    ],
    "K": [
        "##..##",
        "##.##.",
        "####..",
        "###...",
        "####..",
        "##.##.",
        "##..##",
    ],
    " ": ["...."] * 7,
}

HEIGHT = 7


def _bitmap(word: str, gap: int = 1) -> list[str]:
    rows = [""] * HEIGHT
    for i, ch in enumerate(word.upper()):
        glyph = GLYPHS.get(ch, GLYPHS[" "])
        for r in range(HEIGHT):
            rows[r] += glyph[r] + ("." * gap if i < len(word) - 1 else "")
    return rows


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a: str, b: str, t: float) -> str:
    ca, cb = _rgb(a), _rgb(b)
    c = [round(ca[k] + (cb[k] - ca[k]) * t) for k in range(3)]
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


def render_word(word: str, start: str, end: str, shadow: str, scale: int = 2) -> list[Text]:
    bmp = _bitmap(word)
    width = len(bmp[0])
    colors = [_mix(start, end, x / max(width - 1, 1)) for x in range(width)]

    if scale == 1:
        rows = bmp + ["." * width]  # pad to even height
        lines = []
        for top, bottom in zip(rows[0::2], rows[1::2]):
            line = Text()
            for x, (a, b) in enumerate(zip(top, bottom)):
                if a == "#" and b == "#":
                    line.append("█", Style(color=colors[x]))
                elif a == "#":
                    line.append("▀", Style(color=colors[x]))
                elif b == "#":
                    line.append("▄", Style(color=colors[x]))
                else:
                    line.append(" ")
            lines.append(line)
        return lines

    # scale 2: pixel = "██"; shadow offset one pixel right and one row down
    out: list[Text] = []
    for r in range(HEIGHT + 1):
        line = Text()
        for x in range(width + 1):
            on = r < HEIGHT and x < width and bmp[r][x] == "#"
            shade = r > 0 and x > 0 and bmp[r - 1][x - 1] == "#"
            if on:
                line.append("██", Style(color=colors[x]))
            elif shade:
                line.append("██", Style(color=shadow))
            else:
                line.append("  ")
        out.append(line)
    return out


def plain_word(word: str) -> str:
    """Uncoloured scale-2 rendering (for the README)."""
    return "\n".join("".join("██" if c == "#" else "  " for c in row).rstrip() for row in _bitmap(word))
