"""The Witty Pi driver, against a fake I2C bus."""

from __future__ import annotations

import pytest

from clei_frame.hw.wittypi import (
    LOW_VOLTAGE_DISABLED,
    REG_CUT_DELAY,
    REG_LOW_VOLTAGE,
    WittyError,
    WittyPi,
)


class FakeBus:
    """Enough of SMBus for the driver, with a register map."""

    def __init__(self, registers: dict[int, int] | None = None) -> None:
        self.registers = {
            0: 0x36,
            1: 4,
            2: 98,
            11: 3,
            12: 1,
            REG_CUT_DELAY: 50,
            REG_LOW_VOLTAGE: 255,
        }
        self.registers.update(registers or {})
        self.writes: list[tuple[int, int]] = []
        self.fail_writes = False

    def read_byte_data(self, _address: int, register: int) -> int:
        return self.registers.get(register, 0)

    def write_byte_data(self, _address: int, register: int, value: int) -> None:
        if self.fail_writes:
            raise OSError(5, "I/O error")
        self.writes.append((register, value))
        self.registers[register] = value

    def close(self) -> None:
        pass


def test_state_reads_the_documented_registers() -> None:
    state = WittyPi(FakeBus()).state()
    assert state.firmware_id == 0x36
    assert state.input_voltage == pytest.approx(4.98)
    assert state.cut_delay == 5.0
    assert state.low_voltage is None
    assert state.action_reason == "button"


def test_cut_delay_is_written_in_tenths() -> None:
    bus = FakeBus()
    WittyPi(bus).set_cut_delay(25)
    assert bus.writes == [(REG_CUT_DELAY, 250)]


def test_cut_delay_is_range_checked() -> None:
    with pytest.raises(WittyError, match="between 0 and 25"):
        WittyPi(FakeBus()).set_cut_delay(26)


def test_low_voltage_can_be_set_and_disabled() -> None:
    bus = FakeBus()
    board = WittyPi(bus)

    board.set_low_voltage(10.5)
    assert bus.registers[REG_LOW_VOLTAGE] == 105
    assert board.state().low_voltage == pytest.approx(10.5)

    board.set_low_voltage(None)
    assert bus.registers[REG_LOW_VOLTAGE] == LOW_VOLTAGE_DISABLED
    assert board.state().low_voltage is None


def test_a_write_that_does_not_stick_is_an_error() -> None:
    class StubbornBus(FakeBus):
        def write_byte_data(self, address: int, register: int, value: int) -> None:
            # Accepts the write but keeps the old value: a silent failure.
            self.writes.append((register, value))

    with pytest.raises(WittyError, match="read back"):
        WittyPi(StubbornBus()).set_cut_delay(25)


def test_an_io_error_becomes_a_witty_error() -> None:
    bus = FakeBus()
    bus.fail_writes = True
    with pytest.raises(WittyError, match="could not write"):
        WittyPi(bus).set_low_voltage(10.5)


def test_absent_board_is_reported_not_raised() -> None:
    class AbsentBus(FakeBus):
        def read_byte_data(self, address: int, register: int) -> int:
            raise OSError(121, "Remote I/O error")

    assert WittyPi(AbsentBus()).present() is False
