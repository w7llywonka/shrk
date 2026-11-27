"""Mascots: the pixel shark (default) and the pink pixel kitten.

Drawn on a character grid and rendered with half-block characters, so each
terminal cell shows two vertical pixels. The same grid produces the PNG used
for the applications-menu icon.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from rich.style import Style
from rich.text import Text

# K outline · P body · L light fur · D nose · W sparkle · B eyes/sparkle
_HEAD = [
    "...K..........K...",
    "..KPK........KPK..",
    "..KLPK......KPLK..",
    ".KPLLPKKKKKKPLLPK.",
    ".KPPPPPPPPPPPPPPK.",
    "KPPPPPPPPPPPPPPPPK",
    "KPPKKKPPPPPPKKKPPK",
    "KPKWBBKPPPPKWBBKPK",
    "KPKBBBKPPPPKBBBKPK",
    "KPPKKKPPDDPPKKKPPK",
    "KPPPPPPPKKPPPPPPPK",
    ".KPPPPPKPPKPPPPPK.",
    "..KPPPPPPPPPPPPK..",
    "...KKPPPPPPPPKK...",
    "....KPPPPPPPPK....",
    "...KPPPLLLLPPPK...",
    "...KPPLLLLLLPPK...",
    "..KPPPLLLLLLPPPK..",
    "..KPPPPLLLLPPPPK..",
    "..KPLLKPPPPKLLPK..",
    "..KKKKKKKKKKKKKK..",
]
_LEFT = {9: "KKK", 11: "KK."}
_RIGHT = {1: "....W...", 2: "...WBW..", 3: "....W...", 9: "KKK.....", 11: ".KK....."}


def _build() -> list[str]:
    width = 3 + 18 + 8
    grid = [list((_LEFT.get(i, "...") + row + _RIGHT.get(i, "........")).ljust(width, ".")) for i, row in enumerate(_HEAD)]
    tail: set[tuple[int, int]] = set()
    for r in (12, 13):
        tail.update((r, c) for c in range(22, 26))
    for r in range(12, 20):
        tail.update({(r, 25), (r, 26)})
    for r in (18, 19):
        tail.update((r, c) for c in range(18, 27))
    tail |= {(14, 22), (14, 23)}
    for r, c in tail:
        if grid[r][c] in ".K":
            grid[r][c] = "P"
    for r, c in tail:  # outline the tail
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                rr, cc = r + dr, c + dc
                if 0 <= rr < len(grid) and 0 <= cc < width and grid[rr][cc] == ".":
                    grid[rr][cc] = "K"
    return ["".join(row) for row in grid]


KITTEN = _build()

# K outline · B body · H fin highlight · W belly · G gill marks · S cheeks
SHARK = [
    "..................KKKKKKKKK.",
    "................KKBBBBBBWWK.",
    ".K......KKKKK.KKBBBBBBBWWWWK",
    ".KK.....KHBBBKBBBBBBBBWWKKWK",
    ".KBK.....KHBBBBBBBBBBWWKSSKK",
    ".KBBK....KHHBBBBBBKKWWKSSKWK",
    "..KBK....KHBBBBBBSKKWWWKKWWK",
    "..KBKKKKKKBBBBBGBSSWWWWWWWWK",
    "KKKHBBBBBBBBBBBGBBBWWWWWWWK.",
    ".KKKBBBBBBBBBGBBGBWWWWWWWWK.",
    "....KBBBBBBBBBGBBBWWWWWWWWK.",
    "....KBBBBBBBBBBBBWWWWWWWWGK.",
    ".....KBBBBBBBBBBBWWWWWWWGWK.",
    "....KHHKWGBBBBBBWWWWWWWGWWK.",
    ".....KK.KKBBBBBBWWWWWKKWWWK.",
    ".........KBBBBGGWWWKK..KWWK.",
    "........KBBBBBKKKKK.....KK..",
    "........KBBBKK..............",
    "........KBKK................",
    ".........K..................",
]

SHARK_COLORS = {"K": "#4677A3", "B": "#AEDAF0", "H": "#A5C3EB", "W": "#F0F5F8", "G": "#6C7D9B", "S": "#FAAA9B"}

MASCOTS = {"shark": SHARK, "kitten": KITTEN}

PALETTES = {
    "pink": {"K": "#A8467A", "P": "#F7A8C8", "L": "#FFD1E3", "D": "#E27BA6", "W": "#FFFFFF", "B": "#4C8FE0"},
    "sky": {"K": "#3B6E99", "P": "#A8DDF5", "L": "#E0F4FD", "D": "#6FB3F2", "W": "#FFFFFF", "B": "#E27BA6"},
}


def _colors(mascot: str, palette: str) -> dict[str, str]:
    if mascot == "shark":
        return SHARK_COLORS
    return PALETTES.get(palette, PALETTES["pink"])


def render(palette: str = "pink", mascot: str = "shark", scale: int = 1) -> list[Text]:
    """One Text per terminal line. scale=1: two pixel rows per line using
    half blocks; scale=2: one pixel row per line, each pixel two cells wide."""
    art = MASCOTS.get(mascot, SHARK)
    colors = _colors(mascot, palette)
    if scale == 2:
        big: list[Text] = []
        for row in art:
            line = Text()
            for ch in row:
                color = colors.get(ch)
                line.append("██" if color else "  ", Style(color=color) if color else None)
            big.append(line)
        return big
    rows = art + (["." * len(art[0])] if len(art) % 2 else [])
    lines: list[Text] = []
    for top, bottom in zip(rows[0::2], rows[1::2]):
        line = Text()
        for a, b in zip(top, bottom):
            ca, cb = colors.get(a), colors.get(b)
            if ca and cb:
                line.append("▀", Style(color=ca, bgcolor=cb))
            elif ca:
                line.append("▀", Style(color=ca))
            elif cb:
                line.append("▄", Style(color=cb))
            else:
                line.append(" ")
        lines.append(line)
    return lines


def _square(mascot: str) -> list[str]:
    art = MASCOTS.get(mascot, SHARK)
    width = len(art[0])
    pad = (width - len(art)) // 2  # make it square
    return ["." * width] * pad + art + ["." * width] * (width - len(art) - pad)


def png_bytes(size: int, palette: str = "pink", mascot: str = "shark") -> bytes:
    """Transparent size x size PNG of the mascot. Uses whole-pixel scaling
    (centred) when it nearly fills the square, else nearest-neighbour."""
    rows = _square(mascot)
    colors = _colors(mascot, palette)
    width = len(rows)

    def rgba(ch: str) -> bytes:
        hexv = colors.get(ch)
        if not hexv:
            return b"\x00\x00\x00\x00"
        return bytes(int(hexv[i : i + 2], 16) for i in (1, 3, 5)) + b"\xff"

    scale = size // width
    if scale and size - scale * width <= size * 0.15:
        off = (size - scale * width) // 2
        cell = lambda v: (v - off) // scale if off <= v < off + scale * width else -1  # noqa: E731
    else:
        cell = lambda v: v * width // size  # noqa: E731
    cols = [cell(x) for x in range(size)]
    raw = bytearray()
    for y in range(size):
        r = cell(y)
        row = rows[r] if r >= 0 else "." * width
        raw += b"\x00" + b"".join(rgba(row[c]) if c >= 0 else b"\x00\x00\x00\x00" for c in cols)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def write_png(path: Path, scale: int = 8, palette: str = "pink", mascot: str = "shark") -> Path:
    """Transparent PNG of the mascot (for the desktop icon)."""
    size = len(_square(mascot)) * scale
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes(size, palette, mascot))
    return path


ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def ico_bytes(sizes: tuple[int, ...] = ICO_SIZES, palette: str = "pink", mascot: str = "shark") -> bytes:
    """A Windows .ico with PNG-compressed entries (supported since Vista)."""
    images = [png_bytes(s, palette, mascot) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for s, data in zip(sizes, images):
        dim = 0 if s >= 256 else s  # 0 means 256
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + entries + b"".join(images)


def write_ico(path: Path, palette: str = "pink", mascot: str = "shark") -> Path:
    """Icon for the Windows exe and Start Menu shortcut."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ico_bytes(palette=palette, mascot=mascot))
    return path


def write_icon(path: Path) -> Path:
    """--write-icon: .ico for Windows, PNG otherwise (by file extension)."""
    return write_ico(path) if path.suffix.lower() == ".ico" else write_png(path)
