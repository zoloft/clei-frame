#!/usr/bin/env python3
"""Render the screens and a sample photo to PNG, for looking at without a panel.

Used while developing the layout, and before the panel checklist in M2-17.

    CLEI_FRAME_ROOT=/tmp preview python3 tools/preview.py --out /tmp/preview

Output is written at panel resolution, the same images the display adapter
would send.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from clei_frame.imaging import screens
from clei_frame.imaging.pipeline import quantize
from PIL import Image, ImageDraw

PANEL = (1600, 1200)


def sample_photo() -> Image.Image:
    """Something with skin tones, sky, foliage and text — hard in six colours."""
    image = Image.new("RGB", (2400, 1600))
    draw = ImageDraw.Draw(image)
    for y in range(1600):
        shade = int(120 + 100 * y / 1600)
        draw.line([(0, y), (2400, y)], fill=(shade // 2, shade, 255 - shade // 3))
    draw.ellipse([900, 350, 1500, 950], fill=(232, 190, 160))
    draw.ellipse([1050, 520, 1110, 580], fill=(40, 30, 30))
    draw.ellipse([1290, 520, 1350, 580], fill=(40, 30, 30))
    draw.arc([1100, 620, 1300, 800], start=20, end=160, fill=(120, 50, 50), width=18)
    draw.rectangle([0, 1200, 2400, 1600], fill=(76, 140, 60))
    draw.polygon([(200, 1200), (450, 900), (700, 1200)], fill=(40, 90, 45))
    draw.text((120, 130), "Six colours only", fill=(20, 20, 20))
    return image


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("preview"))
    parser.add_argument("--tone", type=float, default=0.5)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    photo = quantize(sample_photo(), PANEL, args.tone)
    photo.save(args.out / "photo.png")

    screens.ready("eink-1a2b3c4d", "Ready", PANEL, args.tone).save(args.out / "ready.png")
    screens.setup(
        "cleiframe://pair?uuid=1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d&code=482913",
        "482913",
        PANEL,
        args.tone,
    ).save(args.out / "setup.png")
    screens.info(
        "eink-1a2b3c4d",
        ["192.168.1.71:8080", "3 photos, 12 MiB", "Battery 4.02 V", "version 0.1.0"],
        PANEL,
        args.tone,
    ).save(args.out / "info.png")
    screens.error("No Wi-Fi", "Open the app to set it up", PANEL, args.tone).save(
        args.out / "error.png"
    )

    print(f"wrote {', '.join(sorted(path.name for path in args.out.glob('*.png')))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
