"""What the four panel buttons mean.

The logic lives here, away from gpiod, so the debounce and the mapping can be
tested without hardware.

Measured on the frame (2026-11-19): one press of button A produced two falling
edges 255 ms apart, so repeats inside ``DEBOUNCE_SECONDS`` are ignored
(decision T19). Button C is GPIO25 on the 13.3" panel, GPIO16 on the smaller
ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Panel button -> BCM pin. Same order as the buttons down the side of the panel.
BUTTON_PINS = {"a": 5, "b": 6, "c": 25, "d": 24}

# A second edge inside this window is the same physical press.
DEBOUNCE_SECONDS = 0.3

ACTIONS = ("next", "previous", "info", "power_off", "none")

# Asking for the information screen twice inside this window opens pairing.
PAIR_AGAIN_SECONDS = 60.0


@dataclass
class ButtonDecoder:
    """Turns pin edges into actions, with per-button debouncing."""

    mapping: dict[str, str] = field(
        default_factory=lambda: {
            "a": "next",
            "b": "previous",
            "c": "info",
            "d": "power_off",
        }
    )
    debounce: float = DEBOUNCE_SECONDS
    _last_seen: dict[str, float] = field(default_factory=dict, repr=False)

    def feed(self, button: str, now: float) -> str | None:
        """Record an edge on ``button`` and return the action to run, if any.

        Returns ``None`` for a repeat inside the debounce window, for an
        unknown button, and for buttons mapped to ``none``.
        """
        if button not in BUTTON_PINS:
            return None

        previous = self._last_seen.get(button)
        if previous is not None and now - previous < self.debounce:
            self._last_seen[button] = now
            return None

        self._last_seen[button] = now
        action = self.mapping.get(button, "none")
        return None if action == "none" else action


@dataclass
class RepeatGesture:
    """Tells a second request soon after the first from a first request.

    The panel buttons report presses only, not how long they are held, so a
    long press is not available without changing the edge handling that was
    measured on the board. Asking twice is the gesture instead: the first
    press of the information button shows the information screen, which says
    that pressing again opens pairing.
    """

    window: float = PAIR_AGAIN_SECONDS
    _armed_at: float | None = field(default=None, repr=False)

    def feed(self, now: float) -> bool:
        """Record a request; True when it is the second one inside the window."""
        if self._armed_at is not None and now - self._armed_at <= self.window:
            self._armed_at = None
            return True
        self._armed_at = now
        return False

    def reset(self) -> None:
        """Forget the first request, because something else happened since."""
        self._armed_at = None
