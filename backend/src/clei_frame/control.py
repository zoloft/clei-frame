"""The control API on a local socket.

The CLI, the HTTP API (M4) and the Bluetooth tunnel (M5) are three transports
over the same object. This module is the first of them: JSON in, JSON out, one
request per connection, over ``/run/clei-frame/api.sock``.

The socket is local-only and owned by the daemon's user, which is what makes
it safe to expose uploads and power control through it without argument
parsing on a shell command line.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path
from typing import Any

from clei_frame import __version__
from clei_frame.config import Settings
from clei_frame.config import load as load_settings
from clei_frame.domain.jobs import Worker
from clei_frame.domain.library import Library
from clei_frame.hw.display import Display, DisplayError
from clei_frame.identity import Identity
from clei_frame.imaging import screens
from clei_frame.paths import Paths
from clei_frame.storage import Photo, Storage

logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 64 * 1024


class CommandError(Exception):
    """A request the service understood but refused."""


class FrameService:
    """Everything the transports are allowed to do."""

    def __init__(
        self,
        *,
        paths: Paths,
        storage: Storage,
        library: Library,
        display: Display,
        worker: Worker,
        settings: Settings,
        identity: Identity,
        led: object | None = None,
    ) -> None:
        self.paths = paths
        self.storage = storage
        self.library = library
        self.display = display
        self.worker = worker
        self.settings = settings
        self.identity = identity
        self.led = led
        self.log_buffer: Any = None
        self.awake_until: float = 0.0
        # Set by the composition root; used by the pairing endpoint and the
        # Bluetooth tunnel, which must behave identically.
        self.pairing: Any = None
        self.tokens: Any = None
        self.on_paired: Any = None
        # Set by the composition root: the Wi-Fi backend and the key material
        # for sealed secrets, shared by HTTP and Bluetooth.
        self.wifi: Any = None
        self.secrets: Any = None
        self.on_network_changed: Any = None
        # The system clock, or its simulator; set by the composition root.
        self.clock: Any = None
        # Whether a Witty Pi answered at startup. Settings alone would claim
        # power management on a frame that has no board.
        self.power_board = False
        self.wifi_result: dict[str, Any] = {}

    # -- drawing -----------------------------------------------------------

    async def paint(self, image, speed: str | None = None) -> None:
        """Draw an image, waiting until the panel has finished with it.

        The LED is on while the panel works: on an e-ink frame a refresh takes
        twenty seconds of apparent nothing, and a light is the only immediate
        feedback the hardware can give.
        """
        chosen = speed or self.settings.display.speed

        def draw() -> None:
            if self.led is not None:
                self.led.set(True)
            try:
                self.display.show(image, chosen)
            finally:
                if self.led is not None:
                    self.led.set(False)

        await self.worker.submit("paint", lambda: asyncio.to_thread(draw))

    async def show_photo(self, photo: Photo) -> None:
        path = self.library.rendered_path(photo)
        from PIL import Image

        with Image.open(path) as image:
            image.load()
            await self.paint(image.copy())
        self.library.mark_shown(photo.id)

    async def show_current(self) -> Photo | None:
        photo = self.library.current() or (self.library.photos() or [None])[0]
        if photo is not None:
            await self.show_photo(photo)
        return photo

    # -- commands ----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        current = self.library.current()
        return {
            "version": __version__,
            "identity": {
                "uuid": self.identity.uuid,
                "short_id": self.identity.short_id,
                "hostname": self.identity.hostname,
                "name": self.settings.frame.name,
            },
            "display": {
                "size": list(self.display.size),
                "speed": self.settings.display.speed,
                "busy": self.worker.busy,
                "pending": self.worker.pending,
                "last_error": self.worker.last_error,
            },
            "photos": {
                "count": len(self.library.photos()),
                "bytes": self.storage.count_photo_bytes(),
                "current": self._photo_dict(current) if current else None,
            },
            "power": {
                "idle_seconds": self.settings.power.idle_seconds,
                # Cutting power needs a board and SYS_UP; without both the
                # frame stays awake, whatever the idle timeout says.
                "managed": (
                    self.settings.power.manage_power
                    and self.settings.power.send_sysup
                    and self.power_board
                ),
                "board": self.power_board,
                "send_sysup": self.settings.power.send_sysup,
            },
        }

    @staticmethod
    def _photo_dict(photo: Photo) -> dict[str, Any]:
        return {
            "id": photo.id,
            "title": photo.title,
            "width": photo.width,
            "height": photo.height,
            "bytes": photo.bytes,
            "added_at": photo.added_at,
        }

    def list_photos(self) -> dict[str, Any]:
        return {"photos": [self._photo_dict(photo) for photo in self.library.photos()]}

    async def add_photo(self, path: str, title: str = "") -> dict[str, Any]:
        photo, created = await asyncio.to_thread(self.library.add, Path(path), title=title)

        # The photo is stored. Whether the panel managed to draw it is a
        # separate fact, and the caller is told which happened.
        shown = False
        display_error = None
        if self.library.current() is None:
            try:
                await self.show_photo(photo)
                shown = True
            except DisplayError as error:
                display_error = str(error)

        result: dict[str, Any] = {
            "photo": self._photo_dict(photo),
            "created": created,
            "shown": shown,
        }
        if display_error:
            result["display_error"] = display_error
        return result

    async def delete_photo(self, photo_id: str) -> dict[str, Any]:
        current = self.library.current()
        was_current = current is not None and current.id == photo_id
        deleted = await asyncio.to_thread(self.library.delete, photo_id)
        if not deleted:
            raise CommandError(f"no photo with id {photo_id}")
        if was_current:
            await self.show_current()
        return {"deleted": photo_id}

    async def show(self, photo_id: str) -> dict[str, Any]:
        photo = self.library.photo(photo_id)
        if photo is None:
            raise CommandError(f"no photo with id {photo_id}")
        await self.show_photo(photo)
        return {"shown": self._photo_dict(photo)}

    async def step(self, direction: int) -> dict[str, Any]:
        photo = self.library.neighbour(direction)
        if photo is None:
            raise CommandError("the library is empty")
        await self.show_photo(photo)
        return {"shown": self._photo_dict(photo)}

    async def request_power_off(self) -> dict[str, Any]:
        """Refuse to halt the Pi while nothing would cut the power.

        Halting with no SYS_UP leaves a powered, unresponsive Pi draining the
        battery, which is worse than staying awake: the user can still press a
        button or reach the app. Until the BUSY reroute is done (O14) the honest
        answer is "not configured", shown on the panel.
        """
        if not self.settings.power.send_sysup:
            logger.warning(
                "power off requested, but SYS_UP is disabled: the Witty Pi would not cut "
                "power (see O14), so the frame stays awake"
            )
            await self.screen(
                "info",
                title="Power off",
                lines=[
                    "Not configured",
                    "The frame would stay",
                    "powered with the Pi halted.",
                    "Press a button to continue.",
                ],
            )
            return {"powered_off": False, "reason": "sysup disabled"}

        raise CommandError("the shutdown sequence arrives with M3-04")

    def power_status(self) -> dict[str, Any]:
        """What the power board says, and what the settings ask of it."""
        from clei_frame.hw.wittypi import WittyError, WittyPi

        result: dict[str, Any] = {
            "manage_power": self.settings.power.manage_power,
            "idle_seconds": self.settings.power.idle_seconds,
            "send_sysup": self.settings.power.send_sysup,
            "low_voltage_setting": self.settings.power.low_voltage,
            "board": None,
        }

        board = WittyPi()
        try:
            if board.present():
                state = board.state()
                result["board"] = {
                    "firmware_id": state.firmware_id,
                    "firmware_revision": state.firmware_revision,
                    "input_voltage": state.input_voltage,
                    "cut_delay": state.cut_delay,
                    "low_voltage": state.low_voltage,
                    "action_reason": state.action_reason,
                }
        except WittyError as error:
            result["error"] = str(error)
        finally:
            board.close()
        return result

    # -- what the HTTP API needs -------------------------------------------

    def photo_payload(self, photo_id: str) -> dict[str, Any] | None:
        photo = self.library.photo(photo_id)
        return self._photo_dict(photo) if photo else None

    def rename_photo(self, photo_id: str, title: str) -> dict[str, Any] | None:
        photo = self.storage.update_photo_title(photo_id, title)
        return self._photo_dict(photo) if photo else None

    def delete_photo_now(self, photo_id: str) -> bool:
        return self.library.delete(photo_id)

    def reorder_photos(self, photo_ids: list[str]) -> None:
        self.storage.reorder(photo_ids)

    def update_settings(self, overrides: dict[str, Any]) -> dict[str, Any]:
        """Apply dotted-key changes, validating before storing anything.

        Wiring facts are refused on purpose: ``power.send_sysup`` and
        ``display.busy_pin`` describe how the boards are connected, and getting
        them wrong wedges the panel (O14). They live in the conffile.
        """
        protected = {"power.send_sysup", "display.busy_pin"}
        refused = protected & set(overrides)
        if refused:
            raise CommandError(
                f"{', '.join(sorted(refused))} is a wiring setting; "
                "edit /etc/clei-frame/config.toml"
            )

        merged = {**self.storage.settings_overrides(), **overrides}
        try:
            candidate = load_settings(self.paths.config_file, merged)
        except Exception as error:  # pydantic's ValidationError, without importing it here
            raise CommandError(str(error)) from error

        self.storage.set_settings_overrides(overrides)
        self.settings = candidate
        self.library.configure(tone=candidate.display.tone, fit=candidate.display.fit)
        logger.info("settings changed: %s", ", ".join(sorted(overrides)))
        return candidate.model_dump()

    def hold_awake(self, seconds: int) -> float:
        """Keep the frame awake for a while, returning the deadline."""
        import time as _time

        self.awake_until = _time.time() + max(1, min(seconds, 86400))
        return self.awake_until

    def log_lines(self, limit: int = 100) -> list[str]:
        return self.log_buffer.lines(limit) if self.log_buffer is not None else []

    def log_tail(self, limit: int = 30, max_bytes: int = 6000) -> dict[str, Any]:
        """The newest log lines that fit one Bluetooth message.

        A frame that failed to join Wi-Fi has no other way to say why: there
        is no network for SSH or HTTP, and the tunnel caps a message at 8 KiB.
        """
        lines = self.log_lines(max(1, min(limit, 200)))
        while len(lines) > 1 and len(json.dumps(lines)) > max_bytes:
            lines = lines[1:]
        return {"lines": lines}

    async def pair(self, code: str, client_name: str) -> dict[str, Any]:
        """Exchange a panel code for a token. Shared by HTTP and Bluetooth."""
        if self.pairing is None or self.tokens is None:
            raise CommandError("pairing is not available on this frame")

        if not self.pairing.verify(code):
            if not self.pairing.is_open():
                raise CommandError("pairing window closed; press a button on the frame")
            raise CommandError("wrong code")

        token, client = self.tokens.issue(client_name)
        # The window closes on success, and the code leaves the panel so it
        # cannot be read off later.
        self.pairing.closed = True
        await self.clear_pairing_screen()
        if self.on_paired is not None:
            await self.on_paired()
        result: dict[str, Any] = {"token": token, "client_id": client.id}
        if self.secrets is not None:
            # Over Bluetooth this is the only way the app can learn the key
            # that seals the Wi-Fi passphrase: a frame with no network cannot
            # answer an HTTP pairing request.
            result["key"] = self.secrets.public_key_b64()
        return result

    # -- the clock ---------------------------------------------------------

    async def set_time(self, unix_time: Any) -> dict[str, Any]:
        """Set the clock from a client, for a frame that has no network."""
        if self.clock is None:
            raise CommandError("this frame cannot set its clock")
        try:
            moment = await asyncio.to_thread(self.clock.set, unix_time)
        except ValueError as error:  # ClockError, without importing it here
            raise CommandError(str(error)) from error
        logger.info("clock set by a client to %d", int(moment))
        return {"unix_time": int(moment)}

    # -- Wi-Fi, shared by HTTP and Bluetooth --------------------------------

    def wifi_summary(self) -> dict[str, Any]:
        """The Wi-Fi part of the status, which must never fail the status."""
        summary = {"connected": False, "ssid": "", "address": "", "signal": 0}
        if self.wifi is None:
            return summary
        try:
            status = self.wifi.status()
        except Exception:
            logger.exception("could not read the Wi-Fi state")
            return summary
        return {
            "connected": status.connected,
            "ssid": status.ssid,
            "address": status.address,
            "signal": status.signal,
        }

    def wifi_status(self) -> dict[str, Any]:
        if self.wifi is None:
            raise CommandError("this frame has no Wi-Fi backend")
        status = self.wifi.status()
        return {
            "connected": status.connected,
            "ssid": status.ssid,
            "address": status.address,
            "signal": status.signal,
            "last_result": self.wifi_result,
        }

    async def wifi_scan(self) -> dict[str, Any]:
        """Scan in a thread: a real scan blocks for seconds on this radio."""
        if self.wifi is None:
            raise CommandError("this frame has no Wi-Fi backend")
        networks = await asyncio.to_thread(self.wifi.scan)
        return {
            "networks": [
                {"ssid": n.ssid, "signal": n.signal, "secured": n.secured} for n in networks
            ]
        }

    def decrypt_secret(self, sealed: str) -> str:
        """Open a sealed secret, or refuse it with a reason a client can act on."""
        if self.secrets is None:
            raise CommandError("this frame has no pairing key yet")
        try:
            return self.secrets.open(sealed)
        except Exception as error:  # SecretError, without importing it here
            raise CommandError(f"password is not sealed for this frame: {error}") from error

    async def wifi_join(self, ssid: str, sealed_password: str, country: str = "") -> dict[str, Any]:
        """Join a network, decrypting the passphrase the app sealed.

        The passphrase must arrive sealed to the key from pairing: the BLE and
        HTTP transports are both unencrypted, and the Wi-Fi password is the one
        secret worth protecting (brain/security.md).
        """
        if self.wifi is None:
            raise CommandError("this frame has no Wi-Fi backend")
        if not ssid.strip():
            raise CommandError("missing SSID")

        password = self.decrypt_secret(sealed_password)

        try:
            await asyncio.to_thread(self.wifi.apply, ssid.strip(), password, country)
        except Exception as error:  # WifiError and anything else
            self.wifi_result = {"ok": False, "ssid": ssid, "detail": str(error)}
            logger.warning("could not join Wi-Fi %s: %s", ssid, error)
            raise CommandError(f"could not join {ssid}: {error}") from error

        self.wifi_result = {"ok": True, "ssid": ssid}
        status = await asyncio.to_thread(self.wifi.status)
        logger.info("joined Wi-Fi %s as %s", ssid, status.address or "an unknown address")
        if self.on_network_changed is not None:
            # A frame that started with no network advertised nothing; without
            # this it would stay invisible on the LAN until the next start.
            try:
                await self.on_network_changed()
            except Exception:
                logger.exception("could not advertise on the new network")
        if self.clock is not None:
            # The time is only synced at boot, and this frame booted offline.
            try:
                await asyncio.to_thread(self.clock.sync)
            except Exception:
                logger.exception("could not ask for a time sync")
        return {"ssid": ssid, "joined": True, "address": status.address}

    async def start_pairing(self) -> dict[str, Any]:
        """Open a pairing window and put the code on the panel."""
        if self.pairing is None:
            raise CommandError("pairing is not available on this frame")

        code = self.pairing.reopen()
        payload = f"cleiframe://pair?uuid={self.identity.uuid}&code={code}&v=1"
        await self.screen("setup", payload=payload, code=code)
        logger.info("pairing window opened")
        return {"code": code, "expires_in": int(self.pairing.lifetime)}

    async def clear_pairing_screen(self) -> None:
        """Put the photo back once pairing is done, so the code is not left up."""
        await self.show_current()

    async def screen(self, kind: str, **fields: Any) -> dict[str, Any]:
        size = self.display.size
        tone = self.settings.display.tone
        if kind == "ready":
            image = screens.ready(
                fields.get("name") or self.settings.frame.name or self.identity.hostname,
                fields.get("detail") or "Ready",
                size,
                tone,
            )
        elif kind == "setup":
            image = screens.setup(fields["payload"], fields["code"], size, tone)
        elif kind == "info":
            image = screens.info(fields.get("title", "Frame"), fields.get("lines", []), size, tone)
        elif kind == "error":
            image = screens.error(
                fields.get("message", "Error"), fields.get("detail", ""), size, tone
            )
        elif kind == "test":
            image = _test_pattern(size)
        else:
            raise CommandError(f"unknown screen: {kind}")
        # Text does not care about the saturation that fast mode trades away.
        await self.paint(image, self.settings.display.screen_speed)
        return {"screen": kind}

    # -- dispatch ----------------------------------------------------------

    async def dispatch(self, command: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            match command:
                case "status":
                    return self.status()
                case "power.status":
                    return self.power_status()
                case "power.off":
                    return await self.request_power_off()
                case "pairing.start":
                    return await self.start_pairing()
                case "logs":
                    return self.log_tail(int(args.get("limit", 30)))
                case "time.set":
                    return await self.set_time(args.get("unix_time"))
                case "wifi.status":
                    return self.wifi_status()
                case "wifi.scan":
                    return await self.wifi_scan()
                case "wifi.join":
                    return await self.wifi_join(
                        str(args["ssid"]), str(args["password"]), str(args.get("country", ""))
                    )
                case "photos.list":
                    return self.list_photos()
                case "photos.add":
                    return await self.add_photo(args["path"], args.get("title", ""))
                case "photos.delete":
                    return await self.delete_photo(args["id"])
                case "display.show":
                    return await self.show(args["id"])
                case "display.next":
                    return await self.step(1)
                case "display.previous":
                    return await self.step(-1)
                case "display.current":
                    photo = await self.show_current()
                    return {"shown": self._photo_dict(photo) if photo else None}
                case "screen":
                    kind = args.get("kind")
                    if not kind:
                        raise CommandError("missing argument: kind")
                    return await self.screen(kind, **{k: v for k, v in args.items() if k != "kind"})
        except KeyError as error:
            raise CommandError(f"missing argument: {error.args[0]}") from error
        except DisplayError as error:
            raise CommandError(str(error)) from error
        raise CommandError(f"unknown command: {command}")


def _test_pattern(size: tuple[int, int]):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(image)
    colours = [(0, 0, 0), (255, 255, 255), (255, 255, 0), (255, 0, 0), (0, 0, 255), (0, 255, 0)]
    band = size[0] // len(colours)
    for index, colour in enumerate(colours):
        draw.rectangle([index * band, 0, (index + 1) * band, size[1]], fill=colour)
    from clei_frame.imaging.palette import palette_image

    return image.quantize(colors=6, palette=palette_image(0.5), dither=Image.Dither.NONE)


# -- transport -------------------------------------------------------------


async def handle_connection(
    service: FrameService, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    """Answer one request per connection."""
    response: dict[str, Any] | None = {"ok": False, "error": "internal error"}
    try:
        line = await asyncio.wait_for(reader.readline(), timeout=30)
        if not line:
            response = None
        elif len(line) > MAX_REQUEST_BYTES:
            response = {"ok": False, "error": "request too large"}
        else:
            response = await _answer(service, line)
    except TimeoutError:
        response = {"ok": False, "error": "timed out"}
    except Exception as error:
        logger.exception("control request failed")
        response = {"ok": False, "error": str(error)}
    finally:
        if response is not None:
            with contextlib.suppress(OSError):
                writer.write((json.dumps(response) + "\n").encode())
                await writer.drain()
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def _answer(service: FrameService, line: bytes) -> dict[str, Any]:
    try:
        request_object = json.loads(line)
        command = request_object["command"]
        args = request_object.get("args", {})
        if not isinstance(command, str) or not isinstance(args, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return {"ok": False, "error": "malformed request"}

    try:
        return {"ok": True, "result": await service.dispatch(command, args)}
    except CommandError as error:
        return {"ok": False, "error": str(error)}


def prepare_socket(socket_path: Path) -> None:
    """Filesystem work for the socket, kept out of the event loop.

    These are two syscalls against a tmpfs path; doing them here keeps the
    async code free of blocking pathlib calls.
    """
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    socket_path.unlink(missing_ok=True)


def secure_socket(socket_path: Path) -> None:
    """Only the frame's own user may drive the panel."""
    socket_path.chmod(0o660)


async def serve(socket_path: Path, service: FrameService) -> asyncio.AbstractServer:
    prepare_socket(socket_path)
    server = await asyncio.start_unix_server(
        lambda reader, writer: handle_connection(service, reader, writer),
        path=str(socket_path),
    )
    secure_socket(socket_path)
    logger.info("control socket listening on %s", socket_path)
    return server


async def request(socket_path: Path, command: str, **args: Any) -> dict[str, Any]:
    """Send one command and return its result, raising on failure."""
    reader, writer = await asyncio.open_unix_connection(str(socket_path))
    try:
        writer.write((json.dumps({"command": command, "args": args}) + "\n").encode())
        await writer.drain()
        line = await reader.readline()
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()

    if not line:
        raise CommandError("the daemon closed the connection without answering")
    response = json.loads(line)
    if not response.get("ok"):
        raise CommandError(response.get("error", "unknown error"))
    return response["result"]
