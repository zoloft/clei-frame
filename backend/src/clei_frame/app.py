"""Entry point for the frame daemon.

Start-up order matters and is deliberate: hardware first, so the frame can draw
and report before anything slow happens, then the local control socket, then
(depending on the milestone) the network. The ready screen is shown as soon as
the panel can be driven, because every second before that is a second the user
stands in front of an unchanged picture.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import socket
import sys
import time

from clei_frame import __version__, logbuffer
from clei_frame.api import Api
from clei_frame.ble.server import BleServer
from clei_frame.ble.tunnel import BleTunnel
from clei_frame.config import load as load_settings
from clei_frame.control import FrameService, serve
from clei_frame.domain.buttons import BUTTON_PINS, ButtonDecoder, RepeatGesture
from clei_frame.domain.jobs import Worker
from clei_frame.domain.library import Library, LibrarySettings
from clei_frame.http_auth import PairingWindow, TokenStore
from clei_frame.hw.buttons import Led, PanelButtons
from clei_frame.hw.display import DisplayError, open_display
from clei_frame.identity import resolve_identity
from clei_frame.imaging import screens
from clei_frame.net import hostname as hostname_module
from clei_frame.net.clock import SimulatedClock, SystemClock
from clei_frame.net.mdns import MdnsService, advertisement_for
from clei_frame.net.secrets import SecretBox
from clei_frame.net.wifi import detect_backend
from clei_frame.paths import Paths
from clei_frame.storage import Storage

logger = logging.getLogger("clei_frame")

READY_SCREEN_SECONDS = 5.0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clei-frame", description="Clei Frame daemon")
    parser.add_argument("--version", action="version", version=f"clei-frame {__version__}")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="log verbosity (default: INFO)",
    )
    parser.add_argument(
        "--sim",
        action="store_true",
        help="write frames to files instead of driving the panel",
    )
    parser.add_argument(
        "--skip-ready",
        action="store_true",
        help="do not show the ready screen on start (faster while developing)",
    )
    return parser


class Frame:
    """The running daemon: devices, services and their lifetime."""

    def __init__(self, *, simulate: bool, show_ready: bool) -> None:
        self.paths = Paths.from_env()
        self.paths.create_directories()

        self.storage = Storage(self.paths.database)
        self.identity = resolve_identity(self.storage)
        self.settings = load_settings(self.paths.config_file, self.storage.settings_overrides())

        self.display = open_display(
            simulate=simulate,
            frame_directory=self.paths.run / "frames",
            speed=self.settings.display.speed,
            busy_pin=self.settings.display.busy_pin,
        )
        self.power_board_present = False
        self._configure_power()
        self.library = Library(
            self.storage,
            self.paths,
            LibrarySettings(
                size=self.display.size,
                tone=self.settings.display.tone,
                fit=self.settings.display.fit,
            ),
        )
        self.worker = Worker()
        self.led = Led()
        self.buttons = PanelButtons(BUTTON_PINS)
        self.decoder = ButtonDecoder(
            mapping={
                "a": self.settings.buttons.a,
                "b": self.settings.buttons.b,
                "c": self.settings.buttons.c,
                "d": self.settings.buttons.d,
            }
        )
        self.pair_gesture = RepeatGesture()
        self.log_buffer = logbuffer.install()
        self.tokens = TokenStore(self.storage)
        # A fixed code is a test affordance for the Bruno collection and only
        # honoured in simulation; on a frame the code is always random.
        fixed_code = os.environ.get("CLEI_FRAME_PAIRING_CODE") if simulate else None
        self.pairing = PairingWindow(code=fixed_code) if fixed_code else PairingWindow()
        self.service = FrameService(
            paths=self.paths,
            storage=self.storage,
            library=self.library,
            display=self.display,
            worker=self.worker,
            settings=self.settings,
            identity=self.identity,
            led=self.led,
        )
        self.service.log_buffer = self.log_buffer
        self.service.power_board = self.power_board_present
        # Pairing lives on the service so HTTP and Bluetooth behave the same.
        self.service.pairing = self.pairing
        self.service.tokens = self.tokens
        self.service.on_paired = self._refresh_advertisement
        self.wifi = detect_backend(self.paths.root)
        self.secrets = SecretBox()
        self.service.wifi = self.wifi
        self.service.secrets = self.secrets
        self.service.on_network_changed = self._advertise_again
        self.service.clock = SimulatedClock() if simulate else SystemClock()
        # The tunnel is created even when disabled, so the tests and the CLI
        # can drive it without a radio.
        self.tunnel = BleTunnel(self.service, self.tokens, staging=self.paths.run / "ble-uploads")
        self.ble = BleServer(
            self.tunnel,
            self.identity,
            name=self.identity.hostname,
            paired=self.tokens.any_paired(),
            secrets=self.secrets,
        )
        self.mdns = MdnsService(self.settings.api.port)
        self.api = Api(
            self.service,
            self.tokens,
            self.pairing,
            on_paired=self._refresh_advertisement,
            secrets=self.secrets,
        ).starlette()
        self._show_ready = show_ready

    def _configure_power(self) -> None:
        """Apply the power settings to the Witty Pi, if there is one.

        A frame without the board is a supported configuration: everything
        here is skipped, and the daemon simply never powers the system off.
        """
        from clei_frame.hw.wittypi import WittyError, WittyPi

        board = WittyPi()
        try:
            if not board.present():
                logger.info("no Witty Pi found; power management is unavailable")
                return
            self.power_board_present = True
            board.set_cut_delay(25.0)
            low = self.settings.power.low_voltage
            board.set_low_voltage(low if low > 0 else None)
            state = board.state()
            logger.info(
                "power board: firmware 0x%02x rev %d, input %.2f V, cut delay %.0f s, "
                "low voltage %s",
                state.firmware_id,
                state.firmware_revision,
                state.input_voltage,
                state.cut_delay,
                "disabled" if state.low_voltage is None else f"{state.low_voltage:.1f} V",
            )
        except WittyError as error:
            logger.warning("could not configure the power board: %s", error)
        finally:
            board.close()

    async def start(self) -> asyncio.AbstractServer:
        await self.worker.start()
        server = await serve(self.paths.control_socket, self.service)
        logger.info(
            "frame %s (%s) ready, %s photos",
            self.identity.hostname,
            self.identity.short_id,
            len(self.library.photos()),
        )
        await self._draw_startup_screen()

        import uvicorn

        config = uvicorn.Config(
            self.api,
            # The app reaches the frame over the LAN; that is the product, and
            # the control surface is behind a bearer token (brain/security.md).
            host="0.0.0.0",  # noqa: S104
            port=self.settings.api.port,
            log_level="warning",
            access_log=False,
            lifespan="off",
        )
        self._http = uvicorn.Server(config)
        self._http_task = asyncio.create_task(self._http.serve(), name="http")
        # "HTTP API on port" must mean the socket is listening: the task is
        # scheduled before it binds, and callers (the image build, the smoke
        # test) connect as soon as they see this line.
        for _ in range(100):
            if self._http.started or self._http_task.done():
                break
            await asyncio.sleep(0.05)
        if self._http.started:
            logger.info("HTTP API on port %d", self.settings.api.port)
        else:
            logger.warning(
                "the HTTP API did not start; the frame is reachable only over "
                "Bluetooth and the control socket"
            )

        self._apply_hostname()
        await self._advertise()
        if self.settings.ble.enabled:
            await self.ble.start()

        self._buttons_task = asyncio.create_task(self._watch_buttons(), name="buttons")
        return server

    async def _watch_buttons(self) -> None:
        """Turn button presses into the actions the mapping asks for."""
        async for name in self.buttons.events():
            action = self.decoder.feed(name, time.monotonic())
            if action is None:
                continue
            logger.info("button %s -> %s", name.upper(), action)
            try:
                await self._run_action(action)
            except Exception:
                logger.exception("action %s failed", action)

    async def _run_action(self, action: str) -> None:
        if action != "info":
            self.pair_gesture.reset()

        if action == "next":
            await self.service.step(1)
        elif action == "previous":
            await self.service.step(-1)
        elif action == "info":
            if self.pair_gesture.feed(time.monotonic()):
                # The way back for a frame whose only paired device is gone:
                # being able to press its buttons is the authority to pair.
                await self.service.start_pairing()
                return
            current = self.library.current()
            await self.service.screen(
                "info",
                title=self.settings.frame.name or self.identity.hostname,
                lines=[
                    f"{self.identity.hostname}.local",
                    f"{len(self.library.photos())} photos",
                    f"showing: {current.title if current else 'nothing'}",
                    f"version {__version__}",
                    "press again to pair a device",
                ],
            )
        elif action == "power_off":
            await self.service.request_power_off()

    def _apply_hostname(self) -> None:
        """Bring the hostname in line with the identity, once.

        Done before mDNS so the service record and the hostname agree from the
        first announcement. A failure is logged, never fatal: a frame with the
        wrong hostname still works, and refusing to start over it would be
        worse.
        """
        wanted = hostname_module.effective_name(
            self.settings.frame.hostname, self.identity.hostname
        )
        try:
            # The running name, not the file: they differ between the first
            # change and the reboot, and it is the running name that sudo and
            # every other tool try to resolve.
            current = socket.gethostname()
            plan = hostname_module.plan(current, wanted, paths=("/etc/hosts",))
            if plan.changed:
                logger.info("hostname will be %s after the next reboot", wanted)
            # Applied even when the name already matches: /etc/hosts may still
            # be missing the loopback entry, which is what makes every sudo
            # complain that the host cannot be resolved.
            hostname_module.apply(plan)
        except Exception as error:
            logger.warning("could not set the hostname: %s", error)

    async def _advertisement(self):
        return advertisement_for(
            identity=self.identity,
            port=self.settings.api.port,
            name=self.settings.frame.name,
            version=__version__,
            paired=self.tokens.any_paired(),
        )

    async def _advertise(self) -> None:
        await self.mdns.start(await self._advertisement())

    async def _advertise_again(self) -> None:
        """Publish on a network that was not there when the daemon started."""
        await self.mdns.update(await self._advertisement())

    async def _refresh_advertisement(self) -> None:
        """Re-publish after pairing, so the TXT record stops saying "not paired"."""
        if self.mdns.advertising:
            await self.mdns.update(await self._advertisement())

    async def _draw_startup_screen(self) -> None:
        """Draw something, but never let a panel fault stop the daemon.

        A frame whose panel fails to refresh is still reachable, still
        configurable and still worth running: the app can be told to try
        again, and the log explains what happened.
        """
        try:
            if not self.tokens.any_paired():
                # A frame nobody has paired is no use as a photo frame: it
                # shows how to pair, and leaves the code up until someone does.
                payload = f"cleiframe://pair?uuid={self.identity.uuid}&code={self.pairing.code}&v=1"
                await self.service.screen("setup", payload=payload, code=self.pairing.code)
                logger.info("pairing screen shown; the code is on the panel")
                return

            if self._show_ready:
                await self._draw_ready_screen()
            else:
                await self.service.show_current()
        except DisplayError as error:
            logger.error("could not draw the startup screen: %s", error)

    async def _draw_ready_screen(self) -> None:
        """Show the ready dialogue, leave it up, then go back to the photo.

        D3 asks for the dialogue to stay visible for five seconds after it has
        been drawn, then disappear. Adding a photo or pressing a button during
        that time simply draws over it, because the worker serialises the
        panel.
        """
        image = screens.ready(
            self.settings.frame.name or self.identity.hostname,
            "Ready",
            self.display.size,
            self.settings.display.tone,
        )
        await self.service.paint(image)
        await asyncio.sleep(READY_SCREEN_SECONDS)
        if not self.worker.busy:
            await self.service.show_current()

    async def stop(self) -> None:
        if getattr(self, "_http", None) is not None:
            self._http.should_exit = True
            with contextlib.suppress(Exception):
                await self._http_task
        self.buttons.stop()
        if getattr(self, "_buttons_task", None) is not None:
            self._buttons_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._buttons_task
        await self.ble.stop()
        await self.mdns.stop()
        self.led.close()
        await self.worker.stop()
        self.display.close()
        self.storage.close()
        self.paths.control_socket.unlink(missing_ok=True)


async def run(simulate: bool, show_ready: bool) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signame in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signame, stop.set)

    frame = Frame(simulate=simulate, show_ready=show_ready)
    logger.info("clei-frame %s starting", __version__)
    server = await frame.start()
    try:
        await stop.wait()
    finally:
        logger.info("clei-frame stopping")
        server.close()
        with contextlib.suppress(Exception):
            await server.wait_closed()
        await frame.stop()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(simulate=args.sim, show_ready=not args.skip_ready))
    return 0


if __name__ == "__main__":
    sys.exit(main())
