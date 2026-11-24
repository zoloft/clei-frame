"""The system clock: setting it, and asking the network for the time.

A frame is off most of the time and has no battery-backed clock it can trust
before the Witty Pi's RTC is wired in, so the time comes from outside: from
NTP once a network exists, or from the app when there is none.

Measured on a freshly flashed card (2026-11-24): DietPi syncs the time once at
boot. A frame that boots without a network and is then given one over
Bluetooth kept the image's build time for the rest of the session, 27 hours
out. Hence `sync`, called after a join.
"""

from __future__ import annotations

import math
import time

from clei_frame.net.wifi import Runner, run_command

# Outside this range the value is a mistake (seconds for milliseconds, a zero,
# a client with no clock of its own), and setting it would be worse than not.
EARLIEST = 1_704_067_200  # 2024-01-01T00:00:00Z
LATEST = 4_102_444_800  # 2100-01-01T00:00:00Z


class ClockError(ValueError):
    """The time is not usable, or the clock could not be set."""


def check(unix_time: object) -> float:
    """Return ``unix_time`` as seconds since the epoch, or refuse it."""
    if isinstance(unix_time, bool) or not isinstance(unix_time, (int, float)):
        raise ClockError("unix_time must be a number of seconds")
    if not math.isfinite(unix_time) or not EARLIEST <= unix_time <= LATEST:
        raise ClockError("unix_time is outside the years 2024 to 2100")
    return float(unix_time)


class SystemClock:
    """The real clock. Setting it needs root, which the daemon has (T10)."""

    def __init__(self, run: Runner = run_command) -> None:
        self._run = run

    def set(self, unix_time: object) -> float:
        moment = check(unix_time)
        try:
            time.clock_settime(time.CLOCK_REALTIME, moment)
        except OSError as error:
            raise ClockError(f"could not set the clock: {error}") from error
        return moment

    def sync(self) -> bool:
        """Ask for a network time sync, without waiting for it.

        Restarting the service is what DietPi's own time sync does, because a
        timesyncd that gave up during an offline boot waits a long time before
        it tries again. On a system without it the command simply fails.
        """
        code, _out, _err = self._run(
            ["systemctl", "--no-block", "restart", "systemd-timesyncd.service"]
        )
        return code == 0


class SimulatedClock:
    """Checks like the real one and remembers what it was asked."""

    def __init__(self) -> None:
        self.set_to: float | None = None
        self.syncs = 0

    def set(self, unix_time: object) -> float:
        self.set_to = check(unix_time)
        return self.set_to

    def sync(self) -> bool:
        self.syncs += 1
        return True
