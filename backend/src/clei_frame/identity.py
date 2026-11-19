"""Who this frame is.

The identity has to survive a reflash of the SD card and be stable across
power cycles, because it is what the app remembers and what the hostname and
mDNS name are built from. It is derived from the Raspberry Pi serial number
when there is one, and otherwise generated once and kept in the database.

The default hostname uses the first eight hex digits of the device UUID
(decision D9); the full UUID travels in the mDNS TXT record and in the
Bluetooth information characteristic, so the short form is only a convenience.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from clei_frame.storage import Storage

# A fixed namespace makes the mapping serial -> UUID reproducible, so a
# reflashed card of the same board is still the same frame.
NAMESPACE = uuid.UUID("6d1f4a3c-6a0e-4d2b-9b7a-2f9f0c7e5a11")

SHORT_ID_LENGTH = 8

SERIAL_SOURCES = (
    Path("/proc/device-tree/serial-number"),
    Path("/sys/firmware/devicetree/base/serial-number"),
)


@dataclass(frozen=True)
class Identity:
    uuid: str
    short_id: str
    hostname: str

    @classmethod
    def from_uuid(cls, value: str) -> Identity:
        parsed = uuid.UUID(value)
        short = parsed.hex[:SHORT_ID_LENGTH]
        return cls(uuid=str(parsed), short_id=short, hostname=f"eink-{short}")


def read_serial() -> str | None:
    """The board serial number, or ``None`` when it cannot be read."""
    for source in SERIAL_SOURCES:
        try:
            raw = source.read_bytes()
        except OSError:
            continue
        serial = raw.replace(b"\x00", b"").decode("ascii", "ignore").strip()
        if serial:
            return serial

    # Older kernels only expose it in cpuinfo.
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text()
    except OSError:
        return None
    match = re.search(r"^Serial\s*:\s*(\S+)$", cpuinfo, re.MULTILINE)
    return match.group(1) if match else None


def derive_uuid(serial: str | None, fallback: str | None = None) -> str:
    """The device UUID, from the serial number when there is one."""
    if serial:
        return str(uuid.uuid5(NAMESPACE, f"clei-frame:{serial}"))
    if fallback:
        return str(uuid.UUID(fallback))
    return str(uuid.uuid4())


def valid_hostname(name: str) -> bool:
    """A single DNS label: what mDNS will advertise without escaping."""
    if not 1 <= len(name) <= 63:
        return False
    return re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", name) is not None


def resolve_identity(storage: Storage) -> Identity:
    """The frame's identity, created once and then kept in the database.

    Deriving it from the serial number means a reflashed card of the same board
    is the same frame; storing it means boards without a serial number still
    keep one identity across reboots.
    """
    stored = storage.state_get("device_uuid")
    if stored:
        return Identity.from_uuid(stored)

    value = derive_uuid(read_serial())
    storage.state_set("device_uuid", value)
    return Identity.from_uuid(value)
