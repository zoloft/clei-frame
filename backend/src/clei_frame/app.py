"""Entry point for the frame daemon.

``clei-frame`` runs this. It is installed as part of the Debian package; the
module is never imported from a source checkout on the frame itself.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys

from clei_frame import __version__

logger = logging.getLogger("clei_frame")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clei-frame", description="Clei Frame daemon")
    parser.add_argument("--version", action="version", version=f"clei-frame {__version__}")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="log verbosity (default: INFO)",
    )
    return parser


async def run() -> None:
    """Run until SIGTERM.

    The staged start-up of the real daemon (hardware, then network, then the
    API) arrives with M2-13 and M3-02. For now the process owns the service
    lifetime so that packaging, the unit file and the log can be exercised.
    """
    stop = asyncio.Event()

    loop = asyncio.get_running_loop()
    for signame in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signame, stop.set)

    logger.info("clei-frame %s started", __version__)
    await stop.wait()
    logger.info("clei-frame stopping")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
