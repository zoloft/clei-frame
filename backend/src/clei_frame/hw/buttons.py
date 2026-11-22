"""Reading the Inky Impression's buttons and LED.

A thin layer over gpiod: the interesting logic (debounce, mapping) is in
``clei_frame.domain.buttons`` and is tested without hardware.

The reader runs in a thread because gpiod's edge wait is blocking; edges are
handed back to the event loop through a queue, which keeps the daemon's main
thread free for the panel worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

# Inky Impression 13.3" LED is GPIO13; on smaller panels it is the same pin.
LED_PIN = 13


class PanelButtons:
    """Streams button presses as ``"a"``/``"b"``/``"c"``/``"d"``."""

    def __init__(self, pins: dict[str, int]) -> None:
        self._pins = pins
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="panel-buttons", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        """Request the lines and push presses into the running loop."""
        try:
            import gpiod
            import gpiodevice
            from gpiod.line import Bias, Direction, Edge

            chip = gpiodevice.find_chip_by_platform()
            offsets = {chip.line_offset_from_id(pin): name for name, pin in self._pins.items()}
            request = chip.request_lines(
                consumer="clei-buttons",
                config={
                    offset: gpiod.LineSettings(
                        direction=Direction.INPUT, bias=Bias.PULL_UP, edge_detection=Edge.FALLING
                    )
                    for offset in offsets
                },
            )
        except Exception as error:
            logger.warning("buttons unavailable: %s", error)
            return

        loop = self._loop
        if loop is None:  # pragma: no cover - events() always sets it first
            logger.warning("buttons started without an event loop")
            return
        try:
            while not self._stop.is_set():
                # gpiod 2.2 has no timeout on read_edge_events; wait first.
                if not request.wait_edge_events(timeout=0.5):
                    continue
                for event in request.read_edge_events():
                    name = offsets.get(event.line_offset)
                    if name:
                        loop.call_soon_threadsafe(self._on_press, name)
        finally:
            with contextlib.suppress(Exception):
                request.release()

    def _on_press(self, name: str) -> None:
        if self._queue is not None:
            self._queue.put_nowait(name)

    _queue: asyncio.Queue | None = None
    _loop: asyncio.AbstractEventLoop | None = None

    async def events(self) -> AsyncIterator[str]:
        """Yield button names as they are pressed."""
        # Captured before the reader thread starts: a thread has no loop of its
        # own, and looking one up there raises "no current event loop".
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self.start()
        try:
            while True:
                yield await self._queue.get()
        finally:
            self.stop()


class Led:
    """The panel's single LED, used to show 'starting' and 'busy'."""

    def __init__(self, pin: int = LED_PIN) -> None:
        self._pin = pin
        self._request = None

    def _ensure(self) -> bool:
        if self._request is not None:
            return True
        try:
            import gpiod
            import gpiodevice
            from gpiod.line import Bias, Direction, Value

            chip = gpiodevice.find_chip_by_platform()
            offset = chip.line_offset_from_id(self._pin)
            self._request = chip.request_lines(
                consumer="clei-led",
                config={
                    offset: gpiod.LineSettings(
                        direction=Direction.OUTPUT,
                        bias=Bias.DISABLED,
                        output_value=Value.INACTIVE,
                    )
                },
            )
            self._offset = offset
        except Exception as error:
            logger.debug("LED unavailable: %s", error)
            return False
        return True

    def set(self, on: bool) -> None:
        if not self._ensure():
            return
        from gpiod.line import Value

        self._request.set_value(self._offset, Value.ACTIVE if on else Value.INACTIVE)

    def pulse(self, seconds: float = 0.2) -> None:
        self.set(True)
        time.sleep(seconds)
        self.set(False)

    def close(self) -> None:
        if self._request is not None:
            with contextlib.suppress(Exception):
                self._request.release()
            self._request = None
