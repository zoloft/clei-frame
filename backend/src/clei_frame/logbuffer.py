"""A small in-memory log buffer, for `/v1/logs` and `clei-framectl`.

DietPi keeps its journal in RAM and the frame is meant to power off, so a
diagnostic endpoint that can only see the current process is still worth
having: it is what a phone can actually fetch when the frame is awake.
"""

from __future__ import annotations

import collections
import logging

CAPACITY = 200


class RingBuffer(logging.Handler):
    """Keeps the last ``capacity`` formatted records."""

    def __init__(self, capacity: int = CAPACITY) -> None:
        super().__init__()
        self._lines: collections.deque[str] = collections.deque(maxlen=capacity)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._lines.append(self.format(record))
        except Exception:
            self.handleError(record)

    def lines(self, limit: int = 100) -> list[str]:
        return list(self._lines)[-limit:]


def install(level: int = logging.INFO) -> RingBuffer:
    """Attach a ring buffer to the root logger and return it."""
    handler = RingBuffer()
    handler.setLevel(level)
    logging.getLogger().addHandler(handler)
    return handler
