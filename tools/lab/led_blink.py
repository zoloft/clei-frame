#!/usr/bin/env python3
"""Blink the Inky Impression's LED (GPIO13).

Plan task M1-12: confirm the LED is reachable with the Witty Pi stacked, and
give the backend a cheap way to show "starting" without a panel refresh.
"""

from __future__ import annotations

import argparse
import time

import gpiod
import gpiodevice
from gpiod.line import Bias, Direction, Value

LED_PIN = 13


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--blinks", type=int, default=5)
    parser.add_argument("--period", type=float, default=0.5, help="seconds on, then off")
    args = parser.parse_args()

    chip = gpiodevice.find_chip_by_platform()
    offset = chip.line_offset_from_id(LED_PIN)
    request = chip.request_lines(
        consumer="lab-led",
        config={
            offset: gpiod.LineSettings(
                direction=Direction.OUTPUT, bias=Bias.DISABLED, output_value=Value.INACTIVE
            )
        },
    )
    try:
        for _ in range(args.blinks):
            request.set_value(offset, Value.ACTIVE)
            time.sleep(args.period)
            request.set_value(offset, Value.INACTIVE)
            time.sleep(args.period)
    finally:
        request.set_value(offset, Value.INACTIVE)
    print(f"blinked {args.blinks} times")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
