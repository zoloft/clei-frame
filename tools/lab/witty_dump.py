#!/usr/bin/env python3
"""Read-only dump of the Witty Pi 4 Mini's I2C registers.

Used by plan task M1-07 to learn what this board actually reports: firmware
version, voltages, current, temperature, real-time clock, alarms and the
reason for the last power action.

This script never writes a register. Anything that changes the board belongs
in the backend, behind tests, not in an experiment.

Register numbers are decimal, as printed in the Witty Pi 4 manual section 15.2
and used by the vendor's own ``utilities.sh``.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass

try:
    from smbus2 import SMBus
except ImportError:  # pragma: no cover - only when run outside the Pi
    print("smbus2 is missing; install python3-smbus2", file=sys.stderr)
    raise SystemExit(2) from None

I2C_BUS = 1
DEFAULT_ADDRESS = 0x08

REG_FIRMWARE_ID = 0
REG_VIN_I = 1
REG_VIN_D = 2
REG_VOUT_I = 3
REG_VOUT_D = 4
REG_IOUT_I = 5
REG_IOUT_D = 6
REG_POWER_MODE = 7
REG_ACTION_REASON = 11
REG_FW_REVISION = 12
REG_CONF_ADDRESS = 16
REG_CONF_DEFAULT_ON = 17
REG_CONF_PULSE_INTERVAL = 18
REG_CONF_LOW_VOLTAGE = 19
REG_CONF_BLINK_LED = 20
REG_CONF_POWER_CUT_DELAY = 21
REG_CONF_RECOVERY_VOLTAGE = 22
REG_CONF_DUMMY_LOAD = 23
REG_SECOND_ALARM1 = 27
REG_MINUTE_ALARM1 = 28
REG_HOUR_ALARM1 = 29
REG_DAY_ALARM1 = 30
REG_FLAG_ALARM1 = 39
REG_FLAG_ALARM2 = 40
REG_TEMPERATURE = 50
REG_RTC_SECONDS = 58
REG_RTC_MINUTES = 59
REG_RTC_HOURS = 60
REG_RTC_DAYS = 61
REG_RTC_WEEKDAYS = 62
REG_RTC_MONTHS = 63
REG_RTC_YEARS = 64

ACTION_REASONS = {
    0: "n/a",
    1: "alarm 1 (startup)",
    2: "alarm 2 (shutdown)",
    3: "button",
    4: "input voltage too low",
    5: "input voltage restored",
    6: "over temperature",
    7: "below temperature",
    8: "alarm 1 delayed",
    9: "USB 5V connected",
    10: "power connected",
    11: "reboot",
    12: "guaranteed wake",
}


def bcd_to_int(value: int) -> int:
    """RTC and alarm registers hold binary-coded decimal."""
    if value == 0xFF:
        return 0
    return (value >> 4) * 10 + (value & 0x0F)


@dataclass
class Dump:
    address: int
    bus: int
    present: bool
    registers: dict[int, int]
    decoded: dict[str, object]


def read_all(bus: SMBus, address: int) -> dict[int, int]:
    registers: dict[int, int] = {}
    for register in range(0, 80):
        try:
            registers[register] = bus.read_byte_data(address, register)
        except OSError:
            # Registers are sparse: a missing one is expected, not an error.
            continue
    return registers


def decode(registers: dict[int, int]) -> dict[str, object]:
    def reg(number: int) -> int:
        return registers.get(number, 0xFF)

    vin = reg(REG_VIN_I) + reg(REG_VIN_D) / 100 if REG_VIN_I in registers else None
    vout = reg(REG_VOUT_I) + reg(REG_VOUT_D) / 100 if REG_VOUT_I in registers else None
    iout = reg(REG_IOUT_I) + reg(REG_IOUT_D) / 100 if REG_IOUT_I in registers else None

    # LM75B: 11-bit signed, 0.125 °C per step, spread over two registers.
    temperature = None
    if REG_TEMPERATURE in registers and REG_TEMPERATURE + 1 in registers:
        raw = ((reg(REG_TEMPERATURE) << 8) | reg(REG_TEMPERATURE + 1)) >> 5
        if raw >= 0x400:
            raw -= 1024
        temperature = raw * 0.125

    rtc = None
    if REG_RTC_YEARS in registers:
        rtc = {
            "year": 2000 + bcd_to_int(reg(REG_RTC_YEARS)),
            "month": bcd_to_int(reg(REG_RTC_MONTHS)),
            "day": bcd_to_int(reg(REG_RTC_DAYS)),
            "weekday": bcd_to_int(reg(REG_RTC_WEEKDAYS)),
            "hour": bcd_to_int(reg(REG_RTC_HOURS)),
            "minute": bcd_to_int(reg(REG_RTC_MINUTES)),
            "second": bcd_to_int(reg(REG_RTC_SECONDS) & 0x7F),
        }

    alarm1 = None
    if REG_DAY_ALARM1 in registers:
        alarm1 = {
            "day": bcd_to_int(reg(REG_DAY_ALARM1)),
            "hour": bcd_to_int(reg(REG_HOUR_ALARM1)),
            "minute": bcd_to_int(reg(REG_MINUTE_ALARM1)),
            "second": bcd_to_int(reg(REG_SECOND_ALARM1)),
        }

    return {
        "firmware_id": f"0x{reg(REG_FIRMWARE_ID):02x}",
        "firmware_revision": reg(REG_FW_REVISION),
        "configured_address": f"0x{reg(REG_CONF_ADDRESS):02x}",
        "action_reason": ACTION_REASONS.get(
            reg(REG_ACTION_REASON), f"unknown ({reg(REG_ACTION_REASON)})"
        ),
        "vin_volts": vin,
        "vout_volts": vout,
        "iout_amps": iout,
        "temperature_celsius": temperature,
        "power_mode": reg(REG_POWER_MODE),
        "default_on": reg(REG_CONF_DEFAULT_ON),
        "pulse_interval_seconds": reg(REG_CONF_PULSE_INTERVAL),
        "low_voltage_threshold": "disabled"
        if reg(REG_CONF_LOW_VOLTAGE) == 255
        else reg(REG_CONF_LOW_VOLTAGE) / 10,
        "recovery_voltage_threshold": "disabled"
        if reg(REG_CONF_RECOVERY_VOLTAGE) == 255
        else reg(REG_CONF_RECOVERY_VOLTAGE) / 10,
        "power_cut_delay_tenths": reg(REG_CONF_POWER_CUT_DELAY),
        "dummy_load": reg(REG_CONF_DUMMY_LOAD),
        "led_blink": reg(REG_CONF_BLINK_LED),
        "rtc": rtc,
        "alarm1_startup": alarm1,
        "flag_alarm1": reg(REG_FLAG_ALARM1),
        "flag_alarm2": reg(REG_FLAG_ALARM2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--bus", type=int, default=I2C_BUS)
    parser.add_argument("--address", type=lambda text: int(text, 0), default=DEFAULT_ADDRESS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    with SMBus(args.bus) as bus:
        try:
            bus.read_byte_data(args.address, REG_FIRMWARE_ID)
        except OSError:
            dump = Dump(args.address, args.bus, False, {}, {})
        else:
            registers = read_all(bus, args.address)
            dump = Dump(args.address, args.bus, True, registers, decode(registers))

    if args.json:
        print(json.dumps(dump.__dict__, indent=2, default=str))
        return 0

    if not dump.present:
        print(f"no Witty Pi answered at 0x{dump.address:02x} on i2c-{dump.bus}")
        return 1

    print(f"Witty Pi 4 at 0x{dump.address:02x} on i2c-{dump.bus}")
    for key, value in dump.decoded.items():
        print(f"  {key:28} {value}")
    print("  raw registers")
    for number, value in dump.registers.items():
        print(f"    {number:3} 0x{value:02x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
