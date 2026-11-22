"""The Witty Pi 4 Mini's registers, and the one GPIO poke it needs.

This module is deliberately small: read the supply, read and write two
settings, and send the SYS_UP pulse. Everything else the backend needs from the
board is a side effect of those.

Two things here are hard-won and documented in `brain/hardware.md`:

* **The power cut delay matters.** The Pi only drives TXD high once the
  ``witty-txd`` overlay is live, a second or two into boot. If the board is
  watching from power-on and the delay is short, it can cut power mid-boot — so
  the delay is raised to its maximum.
* **SYS_UP shares GPIO17 with the panel's BUSY line.** Sending the pulse while
  the panel is wired to that pin clamps BUSY and wedges the controller. The
  pulse is therefore only sent when the configuration says the BUSY line has
  been rerouted (decision T20, question O14).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

I2C_BUS = 1
ADDRESS = 0x08

REG_FIRMWARE_ID = 0
REG_VIN_INTEGER = 1
REG_VIN_FRACTION = 2
REG_ACTION_REASON = 11
REG_FIRMWARE_REVISION = 12
REG_LOW_VOLTAGE = 19
REG_CUT_DELAY = 21
REG_RECOVERY_VOLTAGE = 22

MAX_CUT_DELAY = 25.0
LOW_VOLTAGE_DISABLED = 255

ACTION_REASONS = {
    1: "alarm 1 (startup)",
    2: "alarm 2 (shutdown)",
    3: "button",
    4: "input voltage too low",
    5: "input voltage restored",
    6: "over temperature",
    7: "below temperature",
    11: "reboot",
}

SYSUP_PIN = 17
PULSE_SECONDS = 0.1


class WittyError(RuntimeError):
    """The board did not answer, or would not take a setting."""


@dataclass(frozen=True)
class WittyState:
    firmware_id: int
    firmware_revision: int
    input_voltage: float
    cut_delay: float
    low_voltage: float | None
    action_reason: str


class WittyPi:
    """Thin, verified access to the board's I2C registers."""

    def __init__(
        self, bus: object | None = None, *, bus_number: int = I2C_BUS, address: int = ADDRESS
    ) -> None:
        self._bus = bus
        self._bus_number = bus_number
        self._address = address

    # -- plumbing ----------------------------------------------------------

    def _connection(self):
        """The SMBus object, opened on first use so imports stay cheap."""
        if self._bus is None:
            from smbus2 import SMBus

            self._bus = SMBus(self._bus_number)
        return self._bus

    def close(self) -> None:
        if self._bus is not None and hasattr(self._bus, "close"):
            self._bus.close()
            self._bus = None

    def _read(self, register: int) -> int:
        try:
            return int(self._connection().read_byte_data(self._address, register))
        except OSError as error:
            raise WittyError(
                f"no answer from the Witty Pi at 0x{self._address:02x}: {error}"
            ) from error

    def _write(self, register: int, value: int) -> None:
        try:
            self._connection().write_byte_data(self._address, register, value)
        except OSError as error:
            raise WittyError(f"could not write register {register}: {error}") from error

        read_back = self._read(register)
        if read_back != value:
            raise WittyError(
                f"register {register}: wrote 0x{value:02x}, read back 0x{read_back:02x}"
            )

    # -- reading -----------------------------------------------------------

    def present(self) -> bool:
        try:
            self._read(REG_FIRMWARE_ID)
        except WittyError:
            return False
        return True

    def state(self) -> WittyState:
        low = self._read(REG_LOW_VOLTAGE)
        return WittyState(
            firmware_id=self._read(REG_FIRMWARE_ID),
            firmware_revision=self._read(REG_FIRMWARE_REVISION),
            input_voltage=self._read(REG_VIN_INTEGER) + self._read(REG_VIN_FRACTION) / 100,
            cut_delay=self._read(REG_CUT_DELAY) / 10,
            low_voltage=None if low == LOW_VOLTAGE_DISABLED else low / 10,
            action_reason=ACTION_REASONS.get(self._read(REG_ACTION_REASON), "unknown"),
        )

    # -- writing -----------------------------------------------------------

    def set_cut_delay(self, seconds: float) -> None:
        if not 0 <= seconds <= MAX_CUT_DELAY:
            raise WittyError(f"cut delay must be between 0 and {MAX_CUT_DELAY} seconds")
        self._write(REG_CUT_DELAY, round(seconds * 10))

    def set_low_voltage(self, volts: float | None) -> None:
        """Cut power below ``volts`` on the input, or disable with ``None``."""
        if volts is None:
            self._write(REG_LOW_VOLTAGE, LOW_VOLTAGE_DISABLED)
            return
        if not 0 < volts <= 25.5:
            raise WittyError("low voltage threshold must be between 0 and 25.5 V")
        self._write(REG_LOW_VOLTAGE, round(volts * 10))


def pulse_sysup(pin: int = SYSUP_PIN, *, seconds: float = PULSE_SECONDS) -> None:
    """Send the SYS_UP pulse the board expects, then release the line.

    Only call this when the panel's BUSY line is no longer on ``pin``: driving
    it against the panel is what wedges the controller (decision T20).
    """
    import gpiod
    import gpiodevice
    from gpiod.line import Bias, Direction, Value

    chip = gpiodevice.find_chip_by_platform()
    offset = chip.line_offset_from_id(pin)
    request = chip.request_lines(
        consumer="clei-sysup",
        config={
            offset: gpiod.LineSettings(
                direction=Direction.OUTPUT, bias=Bias.DISABLED, output_value=Value.INACTIVE
            )
        },
    )
    try:
        for level in (Value.ACTIVE, Value.INACTIVE, Value.ACTIVE, Value.INACTIVE):
            request.set_value(offset, level)
            time.sleep(seconds)
    finally:
        # Back to an input, so the line is not driven after the pulse.
        request.release()
    logger.info("SYS_UP pulse sent on GPIO%d", pin)
