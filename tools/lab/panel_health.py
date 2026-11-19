#!/usr/bin/env python3
"""Ask the panel whether it is reachable, and say what is wrong if it is not.

    sudo ~/lab-venv/bin/python panel_health.py
    sudo ~/lab-venv/bin/python panel_health.py --refresh --json

Written after a session spent confusing four different faults: a refresh that
returns early, a BUSY line held low by the power board, a latched controller,
and a loose connector. Each of them looks like "the panel does nothing", and
each is visible here in one run.

Checks, in order:

1. the SPI and GPIO device nodes exist;
2. the panel's EEPROM answers over I2C (which proves power and the bus);
3. whether anything drives the panel's own pins, or whether they float;
4. whether the SPI pins are muxed into the SPI controller;
5. optionally, a refresh, with an account of what BUSY did during it.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

PANEL_PINS = {
    17: "BUSY (also Witty SYS_UP)",
    26: "CS0",
    16: "CS1",
    22: "DC",
    27: "RESET",
    13: "LED",
}

SPI_PINS = (9, 10, 11)


@dataclass
class Report:
    eeprom: dict | None = None
    pins: dict[int, str] = field(default_factory=dict)
    spi_muxed: bool | None = None
    refresh: dict | None = None
    problems: list[str] = field(default_factory=list)
    verdict: str = ""


def check_nodes() -> None:
    for path in ("/dev/spidev0.0", "/dev/i2c-1"):
        print(f"node      {path}: {'present' if Path(path).exists() else 'MISSING'}")


def read_eeprom() -> dict | None:
    try:
        from inky import eeprom
    except ImportError as error:
        print(f"eeprom    cannot import the driver: {error}")
        return None
    try:
        info = eeprom.read_eeprom()
    except Exception as error:
        print(f"eeprom    no answer: {error}")
        return None
    described = str(info)
    print(f"eeprom    answers: {described}")
    return {"description": described}


def classify(pin: int) -> str:
    """Whether the line floats, or is driven by hardware."""
    import gpiod
    import gpiodevice
    from gpiod.line import Bias, Direction

    chip = gpiodevice.find_chip_by_platform()
    offset = chip.line_offset_from_id(pin)

    readings = {}
    for name, bias in (("up", Bias.PULL_UP), ("down", Bias.PULL_DOWN)):
        try:
            request = chip.request_lines(
                consumer="panel-health",
                config={offset: gpiod.LineSettings(direction=Direction.INPUT, bias=bias)},
            )
        except OSError:
            return "claimed"
        try:
            readings[name] = (
                "high" if request.get_value(offset) == gpiod.line.Value.ACTIVE else "low"
            )
        finally:
            request.release()

    if readings["up"] != readings["down"]:
        return "floating"
    return f"driven {readings['up']}"


def probe_pins(report: Report) -> None:
    for pin, label in PANEL_PINS.items():
        state = classify(pin)
        report.pins[pin] = state
        print(f"pin       GPIO{pin:<3} {label:<28} {state}")


def check_spi_mux(report: Report) -> None:
    try:
        files = list(Path("/sys/kernel/debug/pinctrl").glob("*/pinmux-pins"))
        if not files:
            print("spi       pinmux not readable (not root, or no debugfs)")
            return
        text = files[0].read_text()
    except OSError as error:
        print(f"spi       pinmux unreadable: {error}")
        return

    lines = text.splitlines()
    muxed = True
    for pin in SPI_PINS:
        matching = [line for line in lines if line.startswith(f"pin {pin} ")]
        if not matching or "20204000.spi" not in matching[0]:
            muxed = False
            break
    report.spi_muxed = muxed
    print(f"spi       pins 9/10/11 muxed to the controller: {muxed}")


def run_refresh(report: Report, seconds: float) -> None:
    """One refresh with a generous wait, then watch BUSY for a while."""
    import time

    from gpiod.line import Value
    from inky.inky_el133uf1 import Inky
    from PIL import Image

    display = Inky()
    image = Image.new("RGB", (display.width, display.height), (0, 0, 0))
    display.set_image(image)

    display.setup()
    display._refresh_wait = lambda timeout=None: None
    display._busy_wait = lambda timeout=None: None

    started = time.monotonic()
    display.show()
    elapsed = time.monotonic() - started

    # Read BUSY for a while after the refresh, in this thread only.
    highs = 0
    samples = 0
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if display._gpio.get_value(display.busy_pin) == Value.ACTIVE:
            highs += 1
        samples += 1
        time.sleep(0.02)

    report.refresh = {
        "show_seconds": round(elapsed, 1),
        "busy_high_ratio": round(highs / samples, 2) if samples else 0.0,
    }
    print(
        f"refresh   show() returned after {elapsed:.1f}s, "
        f"BUSY high {highs}/{samples} samples afterwards"
    )


def diagnose(report: Report) -> str:
    pins = report.pins
    if report.eeprom is None:
        report.problems.append("the panel's EEPROM does not answer: no power or no I2C")
        return "panel not reachable over I2C at all - check power and the I2C pins"

    if pins.get(17, "").startswith("driven low"):
        report.problems.append(
            "BUSY is held low by hardware: the panel is stuck, or the Witty Pi is holding "
            "SYS_UP (they share GPIO17)"
        )

    if report.spi_muxed is False:
        report.problems.append("the SPI pins are not muxed to the controller: check config.txt")

    if report.refresh and report.refresh["busy_high_ratio"] == 0.0:
        report.problems.append(
            "BUSY never went high during a refresh: no data reaches the panel, "
            "or the line is clamped"
        )

    if report.problems:
        return "; ".join(report.problems)
    return "panel looks healthy"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--refresh", action="store_true", help="also do one timed refresh")
    parser.add_argument(
        "--watch", type=float, default=3.0, help="seconds to watch BUSY after a refresh"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = Report()
    check_nodes()
    report.eeprom = read_eeprom()
    probe_pins(report)
    check_spi_mux(report)
    if args.refresh:
        run_refresh(report, args.watch)
    report.verdict = diagnose(report)

    print()
    print(f"verdict   {report.verdict}")

    if args.json:
        print(json.dumps(report.__dict__, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
