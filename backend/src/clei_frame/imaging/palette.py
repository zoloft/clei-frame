"""The six colours the Spectra 6 panel can actually show.

Index order is our own, and the adapter maps it to the panel's native values.
Two palettes exist because the panel cannot mix inks: a perfectly saturated
palette produces garish photos, and a washed-out one produces mud. The driver
in the `inky` library blends them, and so do we.

The panel's own values (BLACK 0, WHITE 1, YELLOW 2, RED 3, BLUE 5, GREEN 6)
are not contiguous: colour 4 does not exist on this panel.
"""

from __future__ import annotations

from PIL import Image

PALETTE_SIZE = 6

SATURATED: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0),  # black
    (161, 164, 165),  # white
    (208, 190, 71),  # yellow
    (156, 72, 75),  # red
    (61, 59, 94),  # blue
    (58, 91, 70),  # green
)

DESATURATED: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0),
    (255, 255, 255),
    (255, 255, 0),
    (255, 0, 0),
    (0, 0, 255),
    (0, 255, 0),
)

# Our index -> the value the panel expects in its frame buffer.
NATIVE_INDEX: tuple[int, ...] = (0, 1, 2, 3, 5, 6)


def palette_rgb(tone: float) -> list[tuple[int, int, int]]:
    """Blend the two palettes: ``tone`` 0 is pale, 1 is fully saturated."""
    tone = min(max(tone, 0.0), 1.0)
    return [
        (
            round(saturated[0] * tone + pale[0] * (1 - tone)),
            round(saturated[1] * tone + pale[1] * (1 - tone)),
            round(saturated[2] * tone + pale[2] * (1 - tone)),
        )
        for saturated, pale in zip(SATURATED, DESATURATED, strict=True)
    ]


def palette_image(tone: float) -> Image.Image:
    """A one-pixel ``P`` image carrying the palette, for ``Image.quantize``."""
    image = Image.new("P", (1, 1))
    flat: list[int] = []
    for red, green, blue in palette_rgb(tone):
        flat += [red, green, blue]
    image.putpalette(flat)
    return image
