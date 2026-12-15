"""Generate the web app icons in todo/web/static/ (stdlib only).

    python3 scripts/make_icons.py

Draws a white ring with a check mark (the task-row checkbox, ticked) on the
app's accent green. PNGs are full-bleed squares (iOS and Android mask the
corners themselves); the artwork stays inside the maskable safe zone.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "todo" / "web" / "static"
BG = (0x2F, 0x6F, 0x5E)
FG = (0xFF, 0xFF, 0xFF)

# Geometry in units of the icon size (0..1).
RING_R, RING_W = 0.29, 0.05
CHECK = [(0.385, 0.505), (0.468, 0.588), (0.625, 0.430)]
CHECK_W = 0.062
SS = 4  # supersampling per axis


def _seg_dist(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _inside(x: float, y: float) -> bool:
    if abs(math.hypot(x - 0.5, y - 0.5) - RING_R) <= RING_W / 2:
        return True
    return any(_seg_dist(x, y, *CHECK[i], *CHECK[i + 1]) <= CHECK_W / 2
               for i in range(len(CHECK) - 1))


def render_png(size: int) -> bytes:
    rows = bytearray()
    for py in range(size):
        rows.append(0)  # filter: none
        for px in range(size):
            hits = sum(
                _inside((px + (sx + 0.5) / SS) / size, (py + (sy + 0.5) / SS) / size)
                for sy in range(SS) for sx in range(SS))
            a = hits / (SS * SS)
            rows.extend(round(BG[c] + (FG[c] - BG[c]) * a) for c in range(3))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def render_svg() -> str:
    s = 100
    pts = " ".join(f"{x * s:g},{y * s:g}" for x, y in CHECK)
    bg = "#%02x%02x%02x" % BG
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {s} {s}">'
        f'<rect width="{s}" height="{s}" rx="22" fill="{bg}"/>'
        f'<circle cx="50" cy="50" r="{RING_R * s:g}" fill="none" stroke="#fff" stroke-width="{RING_W * s:g}"/>'
        f'<polyline points="{pts}" fill="none" stroke="#fff" stroke-width="{CHECK_W * s:g}" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>\n'
    )


def main() -> None:
    (OUT / "icon.svg").write_text(render_svg())
    for size in (180, 192, 512):
        (OUT / f"icon-{size}.png").write_bytes(render_png(size))
        print(f"wrote icon-{size}.png")


if __name__ == "__main__":
    main()
