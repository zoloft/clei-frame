"""The GATT peripheral, over BlueZ.

A thin layer: it moves bytes between a write characteristic and the tunnel, and
pushes answers out as notifications. Everything interesting — framing,
authentication, dispatch, chunked uploads — lives in `clei_frame.ble.tunnel`,
which is tested without a radio.

Built on `bless` (vendored, see decision T6): it is the release that works with
the `dbus-next` in Debian 13, and the prototype on this board ran it. The
alternative — hand-writing the ObjectManager/GATT D-Bus objects — is a lot of
surface to get wrong for a transport that is a fallback.

Two facts from the hardware shape this file:

* the Witty Pi's SYS_UP and the panel's BUSY share GPIO17, so nothing here
  touches GPIO;
* a Zero W's Bluetooth has no data length extension, so the MTU stays small and
  the protocol is chunked rather than streamed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path

from clei_frame import __version__
from clei_frame.ble import framing
from clei_frame.ble.tunnel import BleTunnel
from clei_frame.identity import Identity

logger = logging.getLogger(__name__)

SERVICE_UUID = "c1e1f0a0-0001-4a00-8000-000000000000"
REQUEST_UUID = "c1e1f0a0-0002-4a00-8000-000000000000"
RESPONSE_UUID = "c1e1f0a0-0003-4a00-8000-000000000000"
INFO_UUID = "c1e1f0a0-0004-4a00-8000-000000000000"

# The address BlueZ reports when the controller has no firmware patch loaded.
PLACEHOLDER_ADDRESSES = {"AA:AA:AA:AA:AA:AA", "00:00:00:00:00:00"}


def controller_usable(root: Path = Path("/")) -> tuple[bool, str]:
    """Whether this adapter can advertise with an identity at all.

    A controller that presents a placeholder address is shared with every other
    board that has the same problem, so nothing it advertises can be trusted.
    """
    for path in (root / "sys" / "class" / "bluetooth").glob("hci*/address"):
        try:
            address = path.read_text().strip().upper()
        except OSError:
            continue
        if address in PLACEHOLDER_ADDRESSES:
            return False, address
    return True, ""


class BleServer:
    """Hosts the service while the frame is awake."""

    def __init__(
        self,
        tunnel: BleTunnel,
        identity: Identity,
        *,
        name: str,
        paired: bool,
        secrets: object | None = None,
    ) -> None:
        self._tunnel = tunnel
        self._identity = identity
        self._name = name
        self._paired = paired
        # The sealing key is public; publishing it here lets a client that is
        # already paired seal a Wi-Fi passphrase without asking over HTTP.
        self._secrets = secrets
        self._server = None
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)
        self._task: asyncio.Task | None = None

    # -- lifecycle ---------------------------------------------------------

    async def start(self) -> bool:
        usable, address = controller_usable()
        if not usable:
            logger.warning(
                "not advertising over Bluetooth: the controller reports the "
                "placeholder address %s (install bluez-firmware)",
                address,
            )
            return False

        try:
            from bless import (
                BlessServer,
                GATTAttributePermissions,
                GATTCharacteristicProperties,
            )
        except ImportError as error:  # pragma: no cover - packaging problem
            logger.warning("bless is unavailable: %s", error)
            return False

        try:
            server = BlessServer(name=self._name, loop=asyncio.get_running_loop())
            await server.add_new_service(SERVICE_UUID)

            await server.add_new_characteristic(
                SERVICE_UUID,
                REQUEST_UUID,
                GATTCharacteristicProperties.write
                | GATTCharacteristicProperties.write_without_response,
                None,
                GATTAttributePermissions.writeable,
            )
            await server.add_new_characteristic(
                SERVICE_UUID,
                RESPONSE_UUID,
                GATTCharacteristicProperties.notify,
                bytearray(),
                GATTAttributePermissions.readable,
            )
            await server.add_new_characteristic(
                SERVICE_UUID,
                INFO_UUID,
                GATTCharacteristicProperties.read,
                bytearray(self._information()),
                GATTAttributePermissions.readable,
            )

            server.read_request = self._on_read
            server.write_request = self._on_write
            await server.start()
        except Exception as error:
            logger.warning("could not start the Bluetooth service: %s", error)
            return False

        self._server = server
        self._task = asyncio.create_task(self._drain(), name="ble-tunnel")
        logger.info("advertising over Bluetooth as %s", self._name)
        return True

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if self._server is not None:
            with contextlib.suppress(Exception):
                await self._server.stop()
            self._server = None
            logger.info("Bluetooth service stopped")

    @property
    def advertising(self) -> bool:
        return self._server is not None

    # -- callbacks ---------------------------------------------------------

    def _information(self) -> bytes:
        """The small readable blob: enough for a scan to be useful."""
        payload = {
            "id": self._identity.uuid,
            "short_id": self._identity.short_id,
            "name": self._name,
            "version": __version__,
            "api": 1,
            "paired": self._paired,
        }
        if self._secrets is not None:
            payload["key"] = self._secrets.public_key_b64()
        return json.dumps(payload, separators=(",", ":")).encode()

    def _on_read(self, characteristic_uuid: str) -> bytes:
        if characteristic_uuid.lower() == INFO_UUID:
            return self._information()
        return b""

    def _on_write(self, characteristic_uuid: str, value: bytes) -> None:
        """Called from the event loop when the app writes to the request characteristic.

        It must return immediately: the answer goes out later as a notification,
        which is why there is a queue rather than a synchronous call here.
        """
        if characteristic_uuid.lower() != REQUEST_UUID:
            return
        self._tunnel_writes(value)

    def _tunnel_writes(self, value: bytes) -> None:
        try:
            self._queue.put_nowait(bytes(value))
        except asyncio.QueueFull:
            logger.warning("Bluetooth write queue is full; dropping a chunk")

    async def _drain(self) -> None:
        """Turn queued writes into answers, one notification each."""
        while True:
            data = await self._queue.get()
            try:
                answer = await self._tunnel.feed(data)
            except Exception:
                logger.exception("Bluetooth frame failed")
                continue
            if answer is not None:
                self._notify(answer)

    def _notify(self, payload: bytes) -> None:
        if self._server is None:
            return
        try:
            characteristic = self._server.get_characteristic(RESPONSE_UUID)
            characteristic.value = bytearray(payload)
            self._server.update_value(SERVICE_UUID, RESPONSE_UUID)
        except Exception:
            logger.debug("could not notify the Bluetooth client")

    # -- test seam ---------------------------------------------------------

    async def feed_for_test(self, data: bytes) -> bytes | None:
        """Run one write through the tunnel the way the radio would."""
        return await self._tunnel.feed(data)


def chunk_for_mtu(payload: bytes, mtu: int = framing.DEFAULT_MTU) -> list[bytes]:
    """Split one encoded response into notifications that fit the MTU."""
    return list(framing.split(payload, mtu))
