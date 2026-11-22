"""Button debouncing and mapping, without hardware."""

from __future__ import annotations

import pytest

from clei_frame.domain.buttons import BUTTON_PINS, ButtonDecoder


def test_buttons_map_to_the_documented_pins() -> None:
    assert BUTTON_PINS == {"a": 5, "b": 6, "c": 25, "d": 24}


def test_a_press_returns_its_action() -> None:
    decoder = ButtonDecoder()
    assert decoder.feed("a", now=10.0) == "next"
    assert decoder.feed("b", now=10.0) == "previous"
    assert decoder.feed("c", now=10.0) == "info"
    assert decoder.feed("d", now=10.0) == "power_off"


def test_a_bounce_inside_the_window_is_ignored() -> None:
    """Measured on the frame: one press produced edges 255 ms apart."""
    decoder = ButtonDecoder(debounce=0.3)
    assert decoder.feed("a", now=10.0) == "next"
    assert decoder.feed("a", now=10.255) is None
    # The window slides: a second bounce keeps the press "open" until there
    # has been 300 ms of quiet.
    assert decoder.feed("a", now=10.6) == "next", "a genuinely separate press must work"


def test_buttons_debounce_independently() -> None:
    decoder = ButtonDecoder()
    assert decoder.feed("a", now=10.0) == "next"
    assert decoder.feed("b", now=10.05) == "previous"


def test_unknown_button_is_ignored() -> None:
    assert ButtonDecoder().feed("z", now=1.0) is None


def test_mapping_can_be_reconfigured() -> None:
    decoder = ButtonDecoder(mapping={"a": "info", "b": "none", "c": "next", "d": "previous"})
    assert decoder.feed("a", now=1.0) == "info"
    assert decoder.feed("b", now=1.0) is None
    assert decoder.feed("c", now=1.0) == "next"


@pytest.mark.parametrize("action", ["next", "previous", "info", "power_off"])
def test_every_action_survives_the_decoder(action: str) -> None:
    decoder = ButtonDecoder(mapping={"a": action, "b": "none", "c": "none", "d": "none"})
    assert decoder.feed("a", now=1.0) == action
