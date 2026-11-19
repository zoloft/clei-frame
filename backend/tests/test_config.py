"""Settings layering."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from clei_frame.config import Settings, expand, load


def write_config(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_defaults_when_nothing_exists(tmp_path: Path) -> None:
    settings = load(tmp_path / "missing.toml")
    assert settings.display.speed == "normal"
    assert settings.display.screen_speed == "fast"
    assert settings.power.idle_seconds == 180
    assert settings.api.port == 8080


def test_conffile_is_applied(tmp_path: Path) -> None:
    path = write_config(
        tmp_path / "config.toml",
        '[display]\nspeed = "normal"\nfit = "contain"\n[api]\nport = 9000\n',
    )
    settings = load(path)
    assert settings.display.speed == "normal"
    assert settings.display.fit == "contain"
    assert settings.api.port == 9000
    # Untouched sections keep their defaults.
    assert settings.power.idle_seconds == 180


def test_api_overrides_beat_the_conffile(tmp_path: Path) -> None:
    path = write_config(tmp_path / "config.toml", '[display]\nspeed = "normal"\n')
    settings = load(path, {"display.speed": "medium", "power.idle_seconds": 60})
    assert settings.display.speed == "medium"
    assert settings.power.idle_seconds == 60


def test_expand_builds_nested_dictionaries() -> None:
    assert expand({"display.speed": "fast", "a.b.c": 1}) == {
        "display": {"speed": "fast"},
        "a": {"b": {"c": 1}},
    }


def test_invalid_value_is_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path / "config.toml", '[display]\nspeed = "warp"\n')
    with pytest.raises(ValidationError):
        load(path)


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    """A typo in the conffile must not be silently ignored."""
    path = write_config(tmp_path / "config.toml", '[display]\nsp33d = "fast"\n')
    with pytest.raises(ValidationError):
        load(path)


def test_settings_are_frozen_enough_to_compare() -> None:
    assert Settings() == Settings()
