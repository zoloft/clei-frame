"""Framing for the Bluetooth tunnel.

A message is ``length (2 bytes LE) | payload``. A frame is cut into pieces that
fit the negotiated MTU and reassembled on the other side. That is the whole
protocol: everything above it is the same JSON the control socket speaks, so
this module has no idea what a photo is.

Kept free of Bluetooth libraries on purpose: the framing is where subtle bugs
live, and it is tested against shared vectors that the Kotlin app will also use
(`api/ble-test-vectors.json`).
"""

from __future__ import annotations

import json
import struct
from collections.abc import Iterator

HEADER = struct.Struct("<H")

# A message longer than this is refused: the frame has 475 MB of RAM, and a
# bug that asks for a 2 GiB buffer should fail loudly.
MAX_MESSAGE = 8 * 1024

# Default ATT MTU minus the 3-byte notification/write overhead.
DEFAULT_MTU = 23
HEADER_OVERHEAD = 3


class FramingError(ValueError):
    """The bytes on the wire are not a valid frame."""


def chunk_size(mtu: int = DEFAULT_MTU) -> int:
    """How many frame bytes fit in one GATT write or notification."""
    if mtu <= HEADER_OVERHEAD:
        raise FramingError(f"MTU {mtu} is too small for a GATT write")
    return mtu - HEADER_OVERHEAD


def encode(message: dict) -> bytes:
    """A message as one framed byte string."""
    payload = json.dumps(message, separators=(",", ":")).encode()
    if len(payload) > MAX_MESSAGE:
        raise FramingError(f"message is {len(payload)} bytes, limit is {MAX_MESSAGE}")
    return HEADER.pack(len(payload)) + payload


def decode_payload(payload: bytes) -> dict:
    """Parse a complete payload, checking it is a JSON object."""
    try:
        message = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FramingError(f"payload is not JSON: {error}") from error
    if not isinstance(message, dict):
        raise FramingError("message must be a JSON object")
    return message


def split(frame: bytes, mtu: int = DEFAULT_MTU) -> Iterator[bytes]:
    """Cut a frame into writes that fit the MTU."""
    size = chunk_size(mtu)
    for start in range(0, len(frame), size):
        yield frame[start : start + size]


class Reassembler:
    """Collects writes until a whole frame has arrived.

    One instance per connection. A malformed length is rejected immediately
    rather than waiting for bytes that will never come.
    """

    def __init__(self, limit: int = MAX_MESSAGE) -> None:
        self._limit = limit
        self._buffer = bytearray()
        self._expected: int | None = None

    def reset(self) -> None:
        self._buffer.clear()
        self._expected = None

    @property
    def waiting_for(self) -> int | None:
        """Bytes still expected, or None when no frame is in progress."""
        if self._expected is None:
            return None
        return self._expected - len(self._buffer) + HEADER.size

    def feed(self, data: bytes) -> list[dict]:
        """Add bytes and return every message that completed."""
        self._buffer.extend(data)
        messages: list[dict] = []

        while True:
            if self._expected is None:
                if len(self._buffer) < HEADER.size:
                    break
                (length,) = HEADER.unpack(self._buffer[: HEADER.size])
                if length > self._limit:
                    self.reset()
                    raise FramingError(f"declared length {length} exceeds the limit {self._limit}")
                self._expected = length

            if len(self._buffer) < HEADER.size + self._expected:
                break

            start = HEADER.size
            payload = bytes(self._buffer[start : start + self._expected])
            del self._buffer[: start + self._expected]
            self._expected = None
            messages.append(decode_payload(payload))

        return messages
