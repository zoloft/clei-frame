"""Status screens: size, palette and that something is actually drawn."""

from __future__ import annotations

import pytest
from PIL import Image

from clei_frame.imaging import screens

PANEL = (1600, 1200)
TONE = 0.5


def ink_ratio(image: Image.Image) -> float:
    """Share of pixels that are not paper white."""
    data = list(image.getdata())
    return sum(1 for value in data if value != screens.WHITE) / len(data)


@pytest.mark.parametrize(
    "make",
    [
        lambda: screens.ready("eink-1a2b3c4d", "Ready", PANEL, TONE),
        lambda: screens.setup("cleiframe://pair?code=123456", "123456", PANEL, TONE),
        lambda: screens.info("Frame", ["192.168.1.71", "0.1.0", "3 photos"], PANEL, TONE),
        lambda: screens.error("No Wi-Fi", "Check the network", PANEL, TONE),
    ],
)
def test_screens_are_panel_sized_and_palettised(make) -> None:
    image = make()
    assert image.size == PANEL
    assert image.mode == "P"
    assert set(image.getdata()) <= set(range(6))


@pytest.mark.parametrize(
    "make",
    [
        lambda: screens.ready("frame", "Ready", PANEL, TONE),
        lambda: screens.setup("payload", "123456", PANEL, TONE),
        lambda: screens.info("Frame", ["one", "two"], PANEL, TONE),
        lambda: screens.error("message", "detail", PANEL, TONE),
    ],
)
def test_screens_have_content(make) -> None:
    image = make()
    ratio = ink_ratio(image)
    assert 0.002 < ratio < 0.95, f"screen is suspiciously empty or entirely dark: {ratio}"


def test_setup_screen_draws_a_qr_code() -> None:
    """The left half carries the QR code; it must not be blank."""
    image = screens.setup("cleiframe://pair?code=123456", "123456", PANEL, TONE)
    left = image.crop((0, 0, 1000, 1200))
    assert ink_ratio(left) > 0.1


def test_ready_screen_is_not_empty() -> None:
    image = screens.ready("eink-1a2b3c4d", "Ready", PANEL, TONE)
    assert ink_ratio(image) > 0.005
