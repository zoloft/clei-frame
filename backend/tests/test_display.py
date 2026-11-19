"""The display adapter, without a panel."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from clei_frame.hw.display import (
    DisplayError,
    SimulatorDisplay,
    native_buffer,
    wait_until_ready,
)


def panel_image(colour_index: int = 1) -> Image.Image:
    image = Image.new("P", (1600, 1200), colour_index)
    image.putpalette(
        [0, 0, 0, 255, 255, 255, 255, 255, 0, 255, 0, 0, 0, 0, 255, 0, 255, 0] + [0] * 750
    )
    return image


def test_native_buffer_maps_around_the_missing_colour() -> None:
    image = Image.new("P", (2, 1))
    image.putpalette([0] * 768)
    image.putdata([0, 4])
    assert native_buffer(image).tolist() == [[0, 5]]


def test_native_buffer_keeps_shape() -> None:
    assert native_buffer(panel_image()).shape == (1200, 1600)


def test_native_buffer_rejects_rgb() -> None:
    with pytest.raises(DisplayError, match="palettised"):
        native_buffer(Image.new("RGB", (10, 10)))


def test_native_buffer_rejects_foreign_indices() -> None:
    image = Image.new("P", (4, 1))
    image.putpalette([0] * 768)
    image.putdata([0, 1, 2, 6])
    with pytest.raises(DisplayError, match="outside"):
        native_buffer(image)


def test_simulator_writes_each_frame(tmp_path: Path) -> None:
    display = SimulatorDisplay(tmp_path / "frames", size=(1600, 1200))
    display.show(panel_image())
    display.show(panel_image())

    frames = sorted((tmp_path / "frames").glob("*.png"))
    assert [frame.name for frame in frames] == ["frame-0001.png", "frame-0002.png"]
    assert display.last_frame == frames[-1]


def test_simulator_rejects_the_wrong_size(tmp_path: Path) -> None:
    display = SimulatorDisplay(tmp_path, size=(1600, 1200))
    with pytest.raises(DisplayError):
        display.show(Image.new("P", (10, 10)))


class FakeDevice:
    """Enough of the driver to exercise the wait."""

    def __init__(self, readings: list[bool]) -> None:
        from gpiod.line import Value

        self._values = [Value.ACTIVE if value else Value.INACTIVE for value in readings]
        self._index = 0
        self.busy_pin = 17
        self._gpio = self

    def get_value(self, _offset: int) -> object:
        value = self._values[min(self._index, len(self._values) - 1)]
        self._index += 1
        return value


def test_wait_returns_once_the_line_has_settled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("clei_frame.hw.display.STABLE_SECONDS", 0.01)
    monkeypatch.setattr("clei_frame.hw.display.POLL_SECONDS", 0.001)
    device = FakeDevice([False, True, True, True, True, True])
    assert wait_until_ready(device, timeout=1.0) >= 0


def test_wait_gives_up_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    """A panel that never reports must still be powered down, not hang."""
    monkeypatch.setattr("clei_frame.hw.display.POLL_SECONDS", 0.001)
    device = FakeDevice([False])
    assert wait_until_ready(device, timeout=0.05) >= 0.05
