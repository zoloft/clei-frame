"""Make the frame findable on the local network.

Two separate jobs, both required for "the app sees it":

* advertise a service with python-zeroconf, so the app can browse rather than
  scan a subnet;
* keep the hostname in step with the device identity (``eink-<short id>``), so
  ``<hostname>.local`` resolves even on networks where the service record is
  filtered.

No avahi dependency: the daemon owns the advertisement, which means it can
withdraw it when it shuts down and change its TXT records at run time.
"""

from __future__ import annotations

import contextlib
import logging
import socket
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

SERVICE_TYPE = "_clei-frame._tcp.local."
API_VERSION = 1


@dataclass(frozen=True)
class Advertisement:
    """What the frame publishes about itself."""

    instance: str
    hostname: str
    address: str
    port: int
    device_id: str
    short_id: str
    name: str
    version: str
    paired: bool

    def properties(self) -> dict[str, str]:
        return {
            "id": self.device_id,
            "short_id": self.short_id,
            "name": self.name,
            "version": self.version,
            "api": str(API_VERSION),
            "paired": "1" if self.paired else "0",
        }


def local_address() -> str | None:
    """The address a device on the LAN would reach us on.

    Connecting a UDP socket sends nothing; it only makes the kernel pick the
    interface and source address it would use for that destination, which is
    exactly what mDNS needs to advertise.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.settimeout(1.0)
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1, never routed
            return probe.getsockname()[0]
    except OSError:
        return None


class MdnsService:
    """Advertises the frame while it is awake."""

    def __init__(self, port: int) -> None:
        self._port = port
        self._zeroconf: Any = None
        self._info: Any = None
        self._advertisement: Advertisement | None = None

    def _build(self, advertisement: Advertisement):
        from zeroconf import ServiceInfo

        return ServiceInfo(
            SERVICE_TYPE,
            f"{advertisement.instance}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(advertisement.address)],
            port=advertisement.port,
            properties=advertisement.properties(),
            server=f"{advertisement.hostname}.local.",
        )

    async def start(self, advertisement: Advertisement) -> bool:
        """Publish the service. Returns False when there is no usable network."""
        if not advertisement.address:
            logger.warning("no local address; not advertising over mDNS")
            return False

        try:
            from zeroconf import IPVersion
            from zeroconf.asyncio import AsyncZeroconf
        except ImportError as error:  # pragma: no cover - packaging problem
            logger.warning("zeroconf is unavailable: %s", error)
            return False

        self._advertisement = advertisement
        # The panel frame talks IPv4 on a home network; IPv6 records only add
        # noise for the app to filter.
        self._zeroconf = AsyncZeroconf(ip_version=IPVersion.V4Only)
        self._info = self._build(advertisement)
        try:
            await self._zeroconf.async_register_service(self._info, allow_name_change=True)
        except Exception as error:
            logger.warning("could not advertise over mDNS: %s", error)
            await self._zeroconf.async_close()
            self._zeroconf = None
            return False

        logger.info(
            "advertising %s.%s on %s:%d",
            advertisement.instance,
            SERVICE_TYPE,
            advertisement.address,
            advertisement.port,
        )
        return True

    async def update(self, advertisement: Advertisement) -> None:
        """Re-publish with new properties, for example after pairing."""
        await self.stop()
        await self.start(advertisement)

    async def stop(self) -> None:
        if self._zeroconf is None:
            return
        if self._info is not None:
            # Unregistering is best effort: we are shutting down either way.
            with contextlib.suppress(Exception):
                await self._zeroconf.async_unregister_service(self._info)
        await self._zeroconf.async_close()
        self._zeroconf = None
        self._info = None

    @property
    def advertising(self) -> bool:
        return self._zeroconf is not None


def advertisement_for(
    *, identity, port: int, name: str, version: str, paired: bool
) -> Advertisement:
    """Build the record from the frame's identity and settings."""
    address = local_address()
    return Advertisement(
        instance=identity.hostname,
        hostname=identity.hostname,
        address=address or "",
        port=port,
        device_id=identity.uuid,
        short_id=identity.short_id,
        name=name.strip() or identity.hostname,
        version=version,
        paired=paired,
    )
