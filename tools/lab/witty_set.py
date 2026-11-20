#!/usr/bin/env python3
"""Write a Witty Pi 4 Mini setting, then read it back.

    sudo ~/lab-venv/bin/python witty_set.py --cut-delay 25
    sudo ~/lab-venv/bin/python witty_set.py --low-voltage 10.5
    sudo ~/lab-venv/bin/python witty_set.py --low-voltage disabled

Why a tool instead of i2cset: every write here is verified by reading the
register back, and the units are translated once, in one place.

Register numbers and units come from the Witty Pi 4 manual (section 15.2) and
the vendor's own ``utilities.sh``:

  19  low voltage threshold, in tenths of a volt, 255 disables it
  21  power cut delay, in tenths of a second, 0.0 to 25.0
  22  recovery voltage threshold, tenths of a volt, 255 disables it

A larger power cut delay matters for this project: the Pi's TXD is only driven
high once the `witty-txd` overlay has been applied, a second or two into boot.
If the board decides the Pi is off before that, it cuts power mid-boot or
mid-refresh, and a cut during a refresh is what latches the panel.
"""

from __future__ import annotations

import argparse
import sys

from smbus2 import SMBus

I2C_BUS = 1
ADDRESS = 0x08

REG_LOW_VOLTAGE = 19
REG_CUT_DELAY = 21
REG_RECOVERY_VOLTAGE = 22

MAX_CUT_DELAY = 25.0


def write_verified(bus: SMBus, register: int, value: int, label: str) -> bool:
    bus.write_byte_data(ADDRESS, register, value)
    read_back = bus.read_byte_data(ADDRESS, register)
    if read_back != value:
        print(
            f"{label}: wrote 0x{value:02x} but read back 0x{read_back:02x}",
            file=sys.stderr,
        )
        return False
    print(f"{label}: set to 0x{value:02x}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--cut-delay",
        type=float,
        metavar="SECONDS",
        help=f"power cut delay after shutdown, 0 to {MAX_CUT_DELAY:.0f}",
    )
    parser.add_argument(
        "--low-voltage",
        metavar="VOLTS|disabled",
        help="cut power below this input voltage, or 'disabled'",
    )
    parser.add_argument("--show", action="store_true", help="print the current values")
    args = parser.parse_args()

    if not (args.cut_delay or args.low_voltage or args.show):
        parser.error("nothing to do: give --cut-delay, --low-voltage or --show")

    with SMBus(I2C_BUS) as bus:
        try:
            bus.read_byte_data(ADDRESS, REG_CUT_DELAY)
        except OSError:
            print("no Witty Pi answered at 0x08 on i2c-1", file=sys.stderr)
            return 1

        if args.show or not (args.cut_delay or args.low_voltage):
            delay = bus.read_byte_data(ADDRESS, REG_CUT_DELAY)
            low = bus.read_byte_data(ADDRESS, REG_LOW_VOLTAGE)
            print(f"cut delay:        {delay / 10:.1f} s (register {delay})")
            print(
                "low voltage:      "
                + ("disabled" if low == 255 else f"{low / 10:.1f} V")
                + f" (register {low})"
            )

        ok = True
        if args.cut_delay is not None:
            if not 0 <= args.cut_delay <= MAX_CUT_DELAY:
                parser.error(f"--cut-delay must be between 0 and {MAX_CUT_DELAY:.0f}")
            ok &= write_verified(bus, REG_CUT_DELAY, round(args.cut_delay * 10), "power cut delay")

        if args.low_voltage is not None:
            if args.low_voltage == "disabled":
                ok &= write_verified(bus, REG_LOW_VOLTAGE, 255, "low voltage threshold")
            else:
                volts = float(args.low_voltage)
                if not 0 < volts <= 25.5:
                    parser.error("--low-voltage must be between 0 and 25.5, or 'disabled'")
                ok &= write_verified(
                    bus, REG_LOW_VOLTAGE, round(volts * 10), "low voltage threshold"
                )

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
