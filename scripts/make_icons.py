"""Generate app icons for every platform from the ecomSetu brand mark.

The mark is simple geometry (two rounded squares + a diagonal "link" — the
*setu*/bridge), so we redraw it in Pillow at 1024px (pixel-identical to
assets/ecomsetu_mark.svg, viewBox 64 → scale 16) and export:

    assets/icons/ecomsetu.ico          Windows (multi-size)
    assets/icons/ecomsetu.icns         macOS   (via iconutil)
    assets/icons/icon_1024.png         master (white app-icon background)
    assets/icons/favicon.png           192px transparent (browser / PWA)
    assets/icons/favicon-512.png       512px transparent (PWA maskable)

Run:  python scripts/make_icons.py   (macOS needed for the .icns step)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "icons"

BLUE = (0, 110, 166, 255)      # #006EA6
AMBER = (242, 169, 0, 255)     # #F2A900
LINK = (53, 145, 196, 255)     # #3591C4
WHITE = (255, 255, 255, 255)
BORDER = (223, 230, 236, 255)  # subtle edge on the white tile

SS = 4                          # supersample factor for crisp edges
MASTER = 1024


def _draw_mark(draw: ImageDraw.ImageDraw, s: float, ox: float = 0, oy: float = 0):
    """Draw the mark; `s` = px per SVG unit (16 → 1024). Matches the SVG exactly."""
    def R(x, y, w, h, r):
        draw.rounded_rectangle([ox + x * s, oy + y * s, ox + (x + w) * s, oy + (y + h) * s],
                               radius=r * s, fill=None)
    # blue square (9,9,24,24 r5), amber square (31,31,24,24 r5)
    draw.rounded_rectangle([ox + 9 * s, oy + 9 * s, ox + 33 * s, oy + 33 * s],
                           radius=5 * s, fill=BLUE)
    draw.rounded_rectangle([ox + 31 * s, oy + 31 * s, ox + 55 * s, oy + 55 * s],
                           radius=5 * s, fill=AMBER)
    # diagonal link (27,27)->(37,37), width 5, round caps
    x1, y1, x2, y2 = 27 * s, 27 * s, 37 * s, 37 * s
    w = 5 * s
    draw.line([ox + x1, oy + y1, ox + x2, oy + y2], fill=LINK, width=int(w))
    rr = w / 2
    for cx, cy in ((x1, y1), (x2, y2)):
        draw.ellipse([ox + cx - rr, oy + cy - rr, ox + cx + rr, oy + cy + rr], fill=LINK)


def render(size: int, background: bool) -> Image.Image:
    """A single square icon at `size`px; `background`=True adds the white tile."""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = big / 64.0
    if background:
        pad = big * 0.02
        d.rounded_rectangle([pad, pad, big - pad, big - pad], radius=big * 0.22,
                            fill=WHITE, outline=BORDER, width=max(1, int(big * 0.006)))
    _draw_mark(d, s)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    master = render(MASTER, background=True)
    master.save(OUT / "icon_1024.png")

    # Windows .ico (embed several sizes; Explorer picks the best).
    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    render(256, background=True).save(
        OUT / "ecomsetu.ico",
        sizes=[(n, n) for n in ico_sizes])

    # Transparent favicons for browser / PWA.
    render(192, background=False).save(OUT / "favicon.png")
    render(512, background=False).save(OUT / "favicon-512.png")

    # macOS .icns via iconutil (needs macOS). Build the .iconset then convert.
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = OUT / "ecomsetu.iconset"
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir()
        specs = [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2),
                 (256, 1), (256, 2), (512, 1), (512, 2)]
        for base, scale in specs:
            px = base * scale
            name = f"icon_{base}x{base}{'@2x' if scale == 2 else ''}.png"
            render(px, background=True).save(iconset / name)
        subprocess.run(["iconutil", "-c", "icns", str(iconset),
                        "-o", str(OUT / "ecomsetu.icns")], check=True)
        shutil.rmtree(iconset)
        print(f"  wrote {OUT/'ecomsetu.icns'}")
    else:
        print("  (skipped .icns — not on macOS or iconutil missing)")

    for f in ("icon_1024.png", "ecomsetu.ico", "favicon.png", "favicon-512.png"):
        p = OUT / f
        print(f"  wrote {p}  ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
