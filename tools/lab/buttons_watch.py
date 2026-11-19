#!/usr/bin/env python3
"""Watch the four Inky buttons and print presses with timestamps.

Plan task M1-12: confirm the buttons are readable with the Witty Pi stacked
and that the 13.3" panel really uses GPIO25 for button C.

Press Ctrl+C to stop.
"""

from __future__ import annotations

import argparse
import time

import gpiod
import gpiodevice
from gpiod.line import Bias, Direction, Edge

# Top to bottom on the panel. C is GPIO16 on smaller panels, GPIO25 on the
# 13.3" Impression.
BUTTONS = {5: "A", 6: "B", 25: "C", 24: "D"}


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--seconds", type=float, default=0, help="stop after this many seconds (0 = forever)"
    )
    args = parser.parse_args()

    chip = gpiodevice.find_chip_by_platform()
    offsets = {chip.line_offset_from_id(pin): name for pin, name in BUTTONS.items()}
    request = chip.request_lines(
        consumer="lab-buttons",
        config={
            offset: gpiod.LineSettings(
                direction=Direction.INPUT, bias=Bias.PULL_UP, edge_detection=Edge.FALLING
            )
            for offset in offsets
        },
    )

    print("watching buttons A, B, C, D; press Ctrl+C to stop")
    deadline = time.monotonic() + args.seconds if args.seconds else None
    started = time.monotonic()
    try:
        while deadline is None or time.monotonic() < deadline:
            # gpiod 2.2 has no timeout on read_edge_events; wait first.
            if not request.wait_edge_events(timeout=1.0):
                continue
            for event in request.read_edge_events():
                print(f"{time.monotonic() - started:8.3f}s  button {offsets[event.line_offset]}")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
