"""The clock: what is accepted, and what a sync asks the system for."""

from __future__ import annotations

import pytest

from clei_frame.net.clock import ClockError, SimulatedClock, SystemClock, check

NOVEMBER_2026 = 1_795_540_000


def test_a_plausible_time_is_accepted() -> None:
    assert check(NOVEMBER_2026) == float(NOVEMBER_2026)


@pytest.mark.parametrize(
    "value",
    [
        0,  # a client with no clock
        NOVEMBER_2026 * 1000,  # milliseconds sent as seconds
        -1,
        float("nan"),
        float("inf"),
        "1795540000",
        None,
        True,
    ],
)
def test_a_time_that_is_a_mistake_is_refused(value: object) -> None:
    with pytest.raises(ClockError):
        check(value)


def test_the_simulator_refuses_what_the_real_clock_would() -> None:
    clock = SimulatedClock()

    with pytest.raises(ClockError):
        clock.set(0)

    assert clock.set_to is None


def test_a_sync_restarts_timesyncd_without_waiting() -> None:
    """Restarting is what gets a timesyncd that gave up offline to try again."""
    calls: list[list[str]] = []

    def run(command: list[str]) -> tuple[int, str, str]:
        calls.append(command)
        return 0, "", ""

    assert SystemClock(run).sync() is True
    assert calls == [["systemctl", "--no-block", "restart", "systemd-timesyncd.service"]]


def test_a_system_without_timesyncd_is_not_an_error() -> None:
    assert SystemClock(lambda _command: (5, "", "Unit not found")).sync() is False
