"""Driving the panel.

Two things here are not obvious and both were measured on the frame
(`brain/hardware.md`):

* The `inky` library decides a refresh is finished part-way through it, then
  powers the panel down and the image is lost. So the adapter installs its own
  wait: BUSY must stay high for 500 ms before the refresh counts as done
  (decision T17).
* BUSY must be read from the same thread that drives SPI. A second thread
  reading the same line races the driver and fails with ``EPERM``, which is why
  there is no polling thread anywhere in this module.

The vendored library is imported lazily, so that this module imports on a
machine with no GPIO and the simulator can be used anywhere.
"""

from __future__ import annotations

import contextlib
import logging
import time
from pathlib import Path
from typing import Protocol

import numpy
from PIL import Image

from clei_frame.imaging.palette import NATIVE_INDEX, PALETTE_SIZE

logger = logging.getLogger(__name__)

Size = tuple[int, int]

# How long BUSY has to stay high before a refresh is believed to be finished.
# A shorter window is not enough: on this panel the line goes high for tens of
# milliseconds between internal phases, and powering the panel down during one
# of those gaps leaves the image unwritten and the controller latched.
STABLE_SECONDS = 2.0

# Measured on the first frame: 10.5 s at fast, 13 s at medium and 23 s at
# normal. The assembled stack has taken 35 s for the same photo, so these caps
# are the vendor's own 65 s bounded per speed rather than a few seconds past
# the old measurement: the cap is only a guard against a missing BUSY line, and
# a cap that expires during a real refresh powers the panel down mid-update.
REFRESH_TIMEOUTS = {"fast": 30.0, "medium": 45.0, "normal": 60.0}
REFRESH_TIMEOUT = REFRESH_TIMEOUTS["normal"]
POLL_SECONDS = 0.02


class DisplayError(RuntimeError):
    """The panel did not do what it was told."""


class Display(Protocol):
    """What the rest of the backend needs from a panel."""

    size: Size

    def show(self, image: Image.Image) -> None: ...

    def close(self) -> None: ...


def native_buffer(image: Image.Image) -> numpy.ndarray:
    """Map our palette indices to the values the panel expects.

    The panel has no colour 4 (black 0, white 1, yellow 2, red 3, blue 5,
    green 6), and this is the same remap the library applies.
    """
    if image.mode != "P":
        raise DisplayError(f"expected a palettised image, got mode {image.mode}")

    used = set(image.getdata())
    if not used <= set(range(PALETTE_SIZE)):
        raise DisplayError(
            f"image uses palette indices outside 0-{PALETTE_SIZE - 1}: {sorted(used)}"
        )

    indices = numpy.array(image, dtype=numpy.uint8)
    table = numpy.array(NATIVE_INDEX, dtype=numpy.uint8)
    return table[indices]


def wait_until_ready(device: object, timeout: float = REFRESH_TIMEOUT) -> float:
    """Block until BUSY has been continuously high, returning the wait time.

    If BUSY never settles within ``timeout`` the wait ends anyway, with a
    warning: the refresh has certainly finished by then, and a frame that
    refuses to power the panel down leaves it in an unknown state. This is
    what happens when a stacked Witty Pi holds the shared BUSY line.

    Reads the line synchronously: see the module docstring for why there is no
    helper thread.
    """
    from gpiod.line import Value

    start = time.monotonic()
    high_since: float | None = None
    while (time.monotonic() - start) < timeout:
        high = device._gpio.get_value(device.busy_pin) == Value.ACTIVE
        now = time.monotonic()
        if not high:
            high_since = None
        elif high_since is None:
            high_since = now
        elif now - high_since >= STABLE_SECONDS:
            return now - start
        time.sleep(POLL_SECONDS)

    logger.warning("the panel never reported ready within %.0fs; powering it down anyway", timeout)
    return time.monotonic() - start


SPEEDS = {"normal": "NORMAL", "medium": "MEDIUM", "fast": "FAST"}


class InkyDisplay:
    """The real panel, through the vendored `inky` driver."""

    def __init__(self, *, speed: str = "normal", busy_pin: int = 17) -> None:
        try:
            from inky.inky_el133uf1 import Inky
        except ImportError as error:  # pragma: no cover - only on a machine without it
            raise DisplayError(f"the inky driver is not available: {error}") from error

        if speed not in SPEEDS:
            raise DisplayError(f"unknown refresh speed: {speed}")

        self._speeds = {
            "normal": Inky.NORMAL,
            "medium": Inky.MEDIUM,
            "fast": Inky.FAST,
        }
        self._device = Inky(speed=self._speeds[speed], busy_pin=busy_pin)
        self.size: Size = (self._device.width, self._device.height)
        self._timeout = REFRESH_TIMEOUTS[speed]
        # Our wait replaces the library's; everything else stays the same.
        self._device._refresh_wait = lambda timeout=None: wait_until_ready(
            self._device, self._timeout
        )
        logger.info(
            "panel ready: %sx%s, %s refresh, BUSY on GPIO%d",
            self.size[0],
            self.size[1],
            speed,
            busy_pin,
        )

    def show(self, image: Image.Image, speed: str | None = None) -> None:
        if image.size != self.size:
            raise DisplayError(f"image is {image.size}, panel is {self.size}")

        if speed is not None:
            if speed not in self._speeds:
                raise DisplayError(f"unknown refresh speed: {speed}")
            # The driver writes the PLL register on every setup(), so the mode
            # can change between refreshes.
            self._device.speed = self._speeds[speed]
            self._timeout = REFRESH_TIMEOUTS[speed]

        self._device.buf = native_buffer(image)
        started = time.monotonic()
        try:
            self._device.show()
        except Exception as error:
            raise DisplayError(f"refresh failed: {error}") from error
        logger.info("panel refreshed in %.1fs", time.monotonic() - started)

    def close(self) -> None:
        gpio = getattr(self._device, "_gpio", None)
        if gpio is not None:
            with contextlib.suppress(Exception):  # releasing is best effort
                gpio.release()
        spi = getattr(self._device, "_spi_bus", None)
        if spi is not None:
            with contextlib.suppress(Exception):
                spi.close()


class SimulatorDisplay:
    """Writes each frame to a PNG instead of driving a panel."""

    def __init__(self, directory: Path, size: Size = (1600, 1200)) -> None:
        self.size = size
        self._directory = directory
        self._directory.mkdir(parents=True, exist_ok=True)
        self._count = 0
        self.last_frame: Path | None = None

    def show(self, image: Image.Image, speed: str | None = None) -> None:
        if image.size != self.size:
            raise DisplayError(f"image is {image.size}, panel is {self.size}")
        self._speed = speed or "fast"
        self._count += 1
        self.last_frame = self._directory / f"frame-{self._count:04d}.png"
        image.save(self.last_frame)
        logger.info("simulated refresh: %s", self.last_frame.name)

    def close(self) -> None:
        pass


def open_display(
    *,
    simulate: bool,
    frame_directory: Path,
    speed: str = "normal",
    busy_pin: int = 17,
) -> Display:
    """The panel the daemon should talk to."""
    if simulate:
        return SimulatorDisplay(frame_directory)
    return InkyDisplay(speed=speed, busy_pin=busy_pin)
