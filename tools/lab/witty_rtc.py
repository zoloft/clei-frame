#!/usr/bin/env python3
"""Read or set the Witty Pi's real-time clock.

Plan task M1-13: the RTC has never been set (it answers with year 2000), so
this proves that writing it from the system clock works and that the board
keeps time while the Pi is powered off.

    sudo ~/lab-venv/bin/python witty_rtc.py            # show
    sudo ~/lab-venv/bin/python witty_rtc.py --set      # system time -> RTC
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

from smbus2 import SMBus

I2C_BUS = 1
ADDRESS = 0x08

# Decimal register numbers, as in the Witty Pi 4 manual.
REG = {
    "second": 58,
    "minute": 59,
    "hour": 60,
    "day": 61,
    "weekday": 62,
    "month": 63,
    "year": 64,
}
ORDER = ["year", "month", "day", "hour", "minute", "second"]


def bcd_to_int(value: int) -> int:
    return (value >> 4) * 10 + (value & 0x0F)


def int_to_bcd(value: int) -> int:
    return ((value // 10) << 4) | (value % 10)


def read_rtc(bus: SMBus) -> dict[str, int]:
    raw = {name: bus.read_byte_data(ADDRESS, reg) for name, reg in REG.items()}
    return {
        "year": 2000 + bcd_to_int(raw["year"]),
        "month": bcd_to_int(raw["month"]),
        "day": bcd_to_int(raw["day"]),
        "weekday": bcd_to_int(raw["weekday"]),
        "hour": bcd_to_int(raw["hour"]),
        "minute": bcd_to_int(raw["minute"]),
        "second": bcd_to_int(raw["second"] & 0x7F),
    }


def write_rtc(bus: SMBus, moment: datetime) -> None:
    values = {
        "year": moment.year - 2000,
        "month": moment.month,
        "day": moment.day,
        "weekday": moment.isoweekday(),
        "hour": moment.hour,
        "minute": moment.minute,
        "second": moment.second,
    }
    for name, value in values.items():
        bus.write_byte_data(ADDRESS, REG[name], int_to_bcd(value))


def format_rtc(rtc: dict[str, int]) -> str:
    return (
        f"{rtc['year']:04d}-{rtc['month']:02d}-{rtc['day']:02d} "
        f"{rtc['hour']:02d}:{rtc['minute']:02d}:{rtc['second']:02d} "
        f"(weekday {rtc['weekday']})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--set", action="store_true", help="write the system time into the RTC")
    parser.add_argument("--bus", type=int, default=I2C_BUS)
    args = parser.parse_args()

    with SMBus(args.bus) as bus:
        before = read_rtc(bus)
        print(f"rtc before:      {format_rtc(before)}")
        print(
            f"system now:      {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} "
            f"({time.strftime('%Z')})"
        )

        if not args.set:
            return 0

        now = datetime.now()
        write_rtc(bus, now)
        after = read_rtc(bus)
        print(f"rtc after write: {format_rtc(after)}")

        written = tuple(after[key] for key in ORDER)
        expected = tuple(
            getattr(now, key) for key in ("year", "month", "day", "hour", "minute", "second")
        )
        if written != expected:
            print(
                f"read back does not match what was written: {written} != {expected}",
                file=sys.stderr,
            )
            return 1
        print("read back matches; the RTC now holds the system time")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
