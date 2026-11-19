"""The photo pipeline: fitting, tone, dithering and thumbnails."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from clei_frame.imaging.palette import NATIVE_INDEX, palette_rgb
from clei_frame.imaging.pipeline import (
    MAX_SOURCE_PIXELS,
    THUMBNAIL_SIZE,
    open_source,
    quantize,
    render,
)

PANEL = (1600, 1200)
TONES = (0.0, 0.5, 1.0)


def save(image: Image.Image, path: Path, **kwargs: object) -> Path:
    image.save(path, **kwargs)
    return path


@pytest.fixture
def photo(tmp_path: Path) -> Path:
    image = Image.new("RGB", (3000, 2000), (30, 90, 160))
    return save(image, tmp_path / "photo.jpg", quality=90)


def test_render_produces_panel_sized_palette_image(photo: Path) -> None:
    result = render(photo, PANEL)
    assert result.rendered.size == PANEL
    assert result.rendered.mode == "P"
    assert result.width == 1600
    assert result.height == 1200


def test_rendered_image_uses_only_palette_colours(photo: Path) -> None:
    rendered = render(photo, PANEL, tone=0.5).rendered
    used = {index for index in rendered.getdata()}
    assert used <= set(range(len(palette_rgb(0.5))))


def test_thumbnail_fits_the_app(photo: Path) -> None:
    thumbnail = render(photo, PANEL).thumbnail
    assert thumbnail.size == THUMBNAIL_SIZE
    assert thumbnail.mode == "RGB"


def test_cover_crops_and_contain_pads() -> None:
    wide = Image.new("RGB", (4000, 1000), (200, 20, 20))

    covered = quantize(wide, PANEL, 0.5, fit="cover")
    contained = quantize(wide, PANEL, 0.5, fit="contain")

    assert covered.size == PANEL
    assert contained.size == PANEL
    # A containing image has white padding at the top; a covering one does not.
    assert contained.getpixel((800, 10)) == 1
    assert covered.getpixel((800, 10)) != 1


def test_tone_changes_the_palette() -> None:
    assert palette_rgb(0.0) != palette_rgb(1.0)
    pale_white = palette_rgb(0.0)[1]
    bold_white = palette_rgb(1.0)[1]
    assert pale_white == (255, 255, 255)
    assert bold_white == (161, 164, 165)


def test_pure_colours_map_to_the_right_index() -> None:
    red = Image.new("RGB", (160, 120), (255, 0, 0))
    quantized = quantize(red, (160, 120), 0.5, dither=False)
    assert quantized.getpixel((80, 60)) == 3  # red


def test_native_index_skips_the_missing_colour() -> None:
    assert NATIVE_INDEX[3] == 3
    assert NATIVE_INDEX[4] == 5
    assert NATIVE_INDEX[5] == 6


def test_exif_orientation_is_applied(tmp_path: Path) -> None:
    """A portrait photo tagged as rotated must come out landscape."""
    image = Image.new("RGB", (600, 400), (10, 200, 10))
    exif = image.getexif()
    exif[274] = 6  # rotate 90
    path = save(image, tmp_path / "rotated.jpg", exif=exif)

    opened = open_source(path)
    assert opened.height > opened.width


def test_oversized_image_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("clei_frame.imaging.pipeline.MAX_SOURCE_PIXELS", 100)
    image = Image.new("RGB", (200, 200), (0, 0, 0))
    path = save(image, tmp_path / "big.png")
    with pytest.raises(ValueError, match="too large"):
        open_source(path)


def test_limit_is_generous_enough_for_a_phone_photo() -> None:
    assert MAX_SOURCE_PIXELS >= 12_000_000
