"""Turn an arbitrary photo into something the panel can show.

Done once, when a photo is uploaded, and stored as a palettised PNG. Drawing it
later is then a file read and an SPI transfer, which matters on a Zero W.

Everything in here is pure: no hardware, no network, so it can be tested on a
laptop and in CI.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

from clei_frame.imaging.palette import PALETTE_SIZE, palette_image

# Refuse absurd inputs instead of exhausting the 475 MB of a Zero W.
MAX_SOURCE_PIXELS = 60_000_000

# Thumbnails are for the app, which never shows them larger than a phone screen.
THUMBNAIL_SIZE = (400, 300)


@dataclass(frozen=True)
class Rendered:
    """The three files a stored photo consists of."""

    rendered: Image.Image
    thumbnail: Image.Image
    width: int
    height: int


def open_source(path: Path) -> Image.Image:
    """Open a photo with its EXIF orientation applied and size bounded."""
    image = Image.open(path)
    if image.width * image.height > MAX_SOURCE_PIXELS:
        raise ValueError(f"image is too large: {image.width}x{image.height}")

    # JPEG can be decoded at a reduced scale, which is much cheaper than
    # decoding 12 megapixels and throwing most of them away.
    image.draft("RGB", (1600 * 2, 1200 * 2))
    image.load()
    return ImageOps.exif_transpose(image)


def fit_to_panel(image: Image.Image, size: tuple[int, int], fit: str) -> Image.Image:
    """Resize to exactly ``size``, cropping or padding as asked."""
    image = image.convert("RGB")
    if fit == "contain":
        # Pad with white: the panel's background is paper-coloured, and a
        # black border looks like a fault.
        return ImageOps.pad(image, size, method=Image.Resampling.LANCZOS, color=(255, 255, 255))
    return ImageOps.fit(image, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))


def quantize(
    image: Image.Image,
    size: tuple[int, int],
    tone: float,
    *,
    dither: bool = True,
    fit: str = "cover",
) -> Image.Image:
    """Produce a palettised image of exactly ``size``."""
    prepared = fit_to_panel(image, size, fit)
    if tone != 0.5:
        prepared = ImageEnhance.Color(prepared).enhance(tone / 0.5)

    return prepared.quantize(
        colors=PALETTE_SIZE,
        palette=palette_image(tone),
        dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE,
    )


def render(
    source: Path,
    size: tuple[int, int],
    *,
    tone: float = 0.5,
    fit: str = "cover",
) -> Rendered:
    """Render one photo: full-size palettised image plus a thumbnail."""
    image = open_source(source)
    rendered = quantize(image, size, tone, dither=True, fit=fit)

    # The thumbnail is for screens, so keep it in colour.
    thumbnail = ImageOps.fit(image.convert("RGB"), THUMBNAIL_SIZE, method=Image.Resampling.LANCZOS)
    return Rendered(
        rendered=rendered,
        thumbnail=thumbnail,
        width=rendered.width,
        height=rendered.height,
    )
