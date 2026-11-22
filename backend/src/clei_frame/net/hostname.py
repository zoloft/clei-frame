"""Keeping the hostname in step with the frame's identity.

The default is ``eink-<first eight hex digits>`` (decision D9); the app may
override it. On this image the hostname is set in two places that both have to
agree, and a half-changed hostname is worse than none:

* ``/etc/hostname``, which systemd reads at boot;
* ``/etc/hosts``, so ``sudo`` and other tools resolve the name locally.

DietPi also keeps its own record in ``/boot/dietpi.txt``; that is reported but
not rewritten, because a frame that changes its hostname and then reboots into
DietPi's value would be very confusing.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from clei_frame.identity import valid_hostname

logger = logging.getLogger(__name__)

HOSTNAME_FILE = Path("/etc/hostname")
HOSTS_FILE = Path("/etc/hosts")
DIETPI_FILE = Path("/boot/dietpi.txt")


class HostnameError(ValueError):
    """The name is not something mDNS and DNS will both accept."""


@dataclass(frozen=True)
class HostnamePlan:
    """What changing the hostname would do, so it can be shown before doing it."""

    current: str
    wanted: str
    changed: tuple[str, ...]


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def _hosts_with_name(content: str, name: str, alias: str = "") -> str:
    """Point 127.0.1.1 at ``name``, keeping every other line.

    ``alias`` is the name the kernel still has until the reboot; without it
    every ``sudo`` in between complains that the host cannot be resolved.
    """
    target = name if not alias or alias == name else f"{name} {alias}"
    lines = content.splitlines()
    kept: list[str] = []
    seen_loopback = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("127.0.1.1"):
            if not seen_loopback:
                kept.append(f"127.0.1.1\t{target}")
                seen_loopback = True
            continue
        kept.append(line)

    if not seen_loopback:
        kept.append(f"127.0.1.1\t{target}")

    return "\n".join(kept).rstrip("\n") + "\n"


def plan(current: str, wanted: str, *, paths: tuple[Path, ...] = ()) -> HostnamePlan:
    """Decide what would change, without touching anything."""
    if not valid_hostname(wanted):
        raise HostnameError(
            f"{wanted!r} is not a valid hostname: lowercase letters, digits and hyphens, "
            "at most 63 characters, not starting or ending with a hyphen"
        )

    changed = []
    if current != wanted:
        changed.append("hostname")
        if paths:
            changed.append("hosts")
    return HostnamePlan(current=current, wanted=wanted, changed=tuple(changed))


def apply(plan_in: HostnamePlan, *, root: Path = Path("/")) -> None:
    """Write the hostname files. Root only, and never during shutdown."""
    hostname_file = root / HOSTNAME_FILE.relative_to("/")
    hosts_file = root / HOSTS_FILE.relative_to("/")

    hostname_file.parent.mkdir(parents=True, exist_ok=True)
    hostname_file.write_text(plan_in.wanted + "\n")

    hosts = _read(hosts_file) or "127.0.0.1\tlocalhost\n"
    hosts_file.write_text(_hosts_with_name(hosts, plan_in.wanted, plan_in.current))

    logger.info("hostname set to %s (a reboot is needed for it to take effect)", plan_in.wanted)


def dietpi_hostname(root: Path = Path("/")) -> str | None:
    """What DietPi thinks the hostname is, for a warning rather than a rewrite."""
    content = _read(root / DIETPI_FILE.relative_to("/"))
    match = re.search(r"^AUTO_SETUP_NET_HOSTNAME=(.+)$", content, re.MULTILINE)
    return match.group(1).strip() if match else None


def effective_name(configured: str, identity_hostname: str) -> str:
    """The name the frame should actually use."""
    return configured.strip() or identity_hostname


def restart_note() -> str:
    """A sentence for the API and the log, because the change is not live."""
    return "the hostname changes after a reboot"
