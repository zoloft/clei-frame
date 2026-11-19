#!/usr/bin/env python3
"""Reproduce the Witty Pi power-off handshake.

Plan step M1-09. The Witty Pi's firmware needs two things after boot before it
will cut power on shutdown:

1. a SYS_UP pulse on GPIO17, four 100 ms levels, as the vendor's daemon does;
2. the Pi's TXD (GPIO14) to go low once the system has halted.

This script sends the pulse and then shuts the system down, so the user can
watch whether the board really cuts power, and how long it takes.

    sudo ~/lab-venv/bin/python sysup_and_halt.py            # pulse, then shutdown
    sudo ~/lab-venv/bin/python sysup_and_halt.py --no-halt  # pulse only
    sudo ~/lab-venv/bin/python sysup_and_halt.py --no-pulse --halt-after 5

The GPIO17 line is returned to input afterwards, so that the panel's BUSY
signal is not fought over for longer than the pulse itself.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

import gpiod
import gpiodevice
from gpiod.line import Bias, Direction, Value

SYSUP_PIN = 17


def pulse_sysup(chip, pulse_seconds: float) -> None:
    offset = chip.line_offset_from_id(SYSUP_PIN)
    request = chip.request_lines(
        consumer="lab-sysup",
        config={
            offset: gpiod.LineSettings(
                direction=Direction.OUTPUT, bias=Bias.DISABLED, output_value=Value.INACTIVE
            )
        },
    )
    try:
        for level in (Value.ACTIVE, Value.INACTIVE, Value.ACTIVE, Value.INACTIVE):
            request.set_value(offset, level)
            print(f"  GPIO{SYSUP_PIN} -> {'high' if level == Value.ACTIVE else 'low'}")
            time.sleep(pulse_seconds)
    finally:
        request.release()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--no-pulse", action="store_true", help="skip SYS_UP, to see what happens without it"
    )
    parser.add_argument("--no-halt", action="store_true", help="pulse only, do not shut down")
    parser.add_argument(
        "--halt-after", type=float, default=5.0, help="seconds between the pulse and shutdown"
    )
    parser.add_argument("--pulse-seconds", type=float, default=0.1)
    args = parser.parse_args()

    if args.no_pulse:
        print(f"skipping SYS_UP on GPIO{SYSUP_PIN}")
    else:
        chip = gpiodevice.find_chip_by_platform()
        print(f"sending SYS_UP pulse on GPIO{SYSUP_PIN} ({args.pulse_seconds}s per level)")
        pulse_sysup(chip, args.pulse_seconds)

    if args.no_halt:
        print("not shutting down (--no-halt)")
        exit_now(0)
        return 0

    print(f"shutting down in {args.halt_after:.0f}s; watch whether the board cuts power")
    time.sleep(args.halt_after)
    # A plain shutdown, not a poweroff --halt: the Witty Pi needs the system to
    # halt so that TXD falls, and then cuts power itself.
    code = subprocess.call(["/usr/sbin/shutdown", "-h", "now"])
    exit_now(code)


def exit_now(code: int) -> None:
    """Leave immediately.

    Releasing gpiod lines and tearing the interpreter down can hang under
    systemd on this board: the oneshot unit that sends SYS_UP was killed at
    its timeout, after the pulse had already been sent. Everything that
    matters is done by then, so skip the teardown.
    """
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    sys.exit(main())
