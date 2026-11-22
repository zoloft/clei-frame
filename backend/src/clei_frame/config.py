"""Typed settings and how they are layered.

Precedence, lowest first (decision T14):

1. the defaults in this module,
2. ``/etc/clei-frame/config.toml``, the Debian conffile an administrator edits,
3. values changed through the API, which live in the database.

Settings changed through the API are stored as flat dotted keys
(``display.speed``), so that a single change does not have to rewrite a whole
section.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class FrameSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field("", description="shown in the app; empty means the hostname")
    hostname: str = Field(
        "",
        description="mDNS/DNS name; empty means eink-<short id>. Changing it needs a reboot",
    )


class DisplaySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speed: Literal["normal", "medium", "fast"] = Field(
        "normal", description="refresh mode for photos: normal measured best on the panel"
    )
    screen_speed: Literal["normal", "medium", "fast"] = Field(
        "fast", description="refresh mode for text screens, where saturation does not matter"
    )
    fit: Literal["cover", "contain"] = Field("cover", description="how photos fill 1600x1200")
    tone: float = Field(
        0.5, ge=0.0, le=1.0, description="0 pale, 1 fully saturated, before dithering"
    )
    busy_pin: int = Field(
        17,
        ge=0,
        le=27,
        description="BCM pin the panel's BUSY line is wired to after the reroute",
    )


class PowerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idle_seconds: int = Field(180, ge=0, description="idle time before power off; 0 disables")
    manage_power: bool = Field(True, description="power the frame off when idle")
    low_voltage: float = Field(
        0.0,
        ge=0.0,
        le=25.5,
        description="shut down below this input voltage; 0 disables",
    )
    send_sysup: bool = Field(
        False,
        description="send the Witty Pi's SYS_UP pulse; only safe once BUSY is rerouted off GPIO17",
    )


ButtonAction = Literal["next", "previous", "info", "power_off", "none"]


class ButtonSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: ButtonAction = Field("next", description="top button")
    b: ButtonAction = Field("previous")
    c: ButtonAction = Field("info", description="GPIO25 on the 13.3-inch panel")
    d: ButtonAction = Field("power_off", description="bottom button")


class BleSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(True, description="advertise and serve the BLE tunnel while awake")


class ApiSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port: int = Field(8080, ge=1, le=65535)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame: FrameSettings = Field(default_factory=FrameSettings)
    display: DisplaySettings = Field(default_factory=DisplaySettings)
    power: PowerSettings = Field(default_factory=PowerSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    ble: BleSettings = Field(default_factory=BleSettings)
    buttons: ButtonSettings = Field(default_factory=ButtonSettings)


def expand(overrides: Mapping[str, Any]) -> dict[str, Any]:
    """Turn ``{"display.speed": "normal"}`` into a nested dict."""
    nested: dict[str, Any] = {}
    for key, value in overrides.items():
        parts = key.split(".")
        cursor = nested
        for part in parts[:-1]:
            cursor = cursor.setdefault(part, {})
        cursor[parts[-1]] = value
    return nested


def deepened(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    """Merge ``overlay`` into ``base`` recursively, overlaid values winning."""
    result: dict[str, Any] = dict(base)
    for key, value in overlay.items():
        existing = result.get(key)
        if isinstance(existing, Mapping) and isinstance(value, Mapping):
            result[key] = deepened(existing, value)
        else:
            result[key] = value
    return result


def read_config_file(path: Path) -> dict[str, Any]:
    """Parse the conffile, tolerating its absence."""
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text())


def load(
    config_file: Path,
    overrides: Mapping[str, Any] | None = None,
) -> Settings:
    """Build the effective settings.

    ``overrides`` are the dotted keys stored by the API. Invalid values raise
    ``pydantic.ValidationError`` rather than being silently dropped: a frame
    that quietly ignores a setting is worse than one that refuses to start.
    """
    data = deepened(read_config_file(config_file), expand(overrides or {}))
    return Settings.model_validate(data)
