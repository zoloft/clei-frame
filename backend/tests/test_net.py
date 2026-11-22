"""mDNS records and hostname files, without touching the real system."""

from __future__ import annotations

from pathlib import Path

import pytest

from clei_frame.identity import Identity
from clei_frame.net import hostname as hostname_module
from clei_frame.net.hostname import (
    HostnamePlan,
    apply,
    effective_name,
    plan,
)
from clei_frame.net.mdns import advertisement_for, local_address

IDENTITY = Identity.from_uuid("1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d")


# -- mDNS ------------------------------------------------------------------


def test_advertisement_carries_what_the_app_needs() -> None:
    advertisement = advertisement_for(
        identity=IDENTITY,
        port=8080,
        name="Hallway",
        version="0.1.0",
        paired=True,
    )

    properties = advertisement.properties()
    assert properties["id"] == IDENTITY.uuid
    assert properties["short_id"] == "1a2b3c4d"
    assert properties["name"] == "Hallway"
    assert properties["api"] == "1"
    assert properties["paired"] == "1"
    assert advertisement.hostname == "eink-1a2b3c4d"


def test_the_instance_name_is_the_hostname() -> None:
    advertisement = advertisement_for(
        identity=IDENTITY, port=8080, name="", version="0.1.0", paired=False
    )
    assert advertisement.instance == "eink-1a2b3c4d"
    assert advertisement.properties()["paired"] == "0"


def test_a_missing_name_falls_back_to_the_hostname() -> None:
    advertisement = advertisement_for(
        identity=IDENTITY, port=8080, name="   ", version="0.1.0", paired=False
    )
    assert advertisement.properties()["name"] == "eink-1a2b3c4d"


def test_local_address_is_a_real_address_or_none() -> None:
    address = local_address()
    if address is not None:
        parts = address.split(".")
        assert len(parts) == 4
        assert all(part.isdigit() for part in parts)


# -- hostname --------------------------------------------------------------


def write(tmp_path: Path, relative: str, content: str) -> Path:
    path = tmp_path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_default_name_comes_from_identity() -> None:
    assert effective_name("", IDENTITY.hostname) == "eink-1a2b3c4d"
    assert effective_name("Hallway", IDENTITY.hostname) == "Hallway"


def test_plan_reports_a_change() -> None:
    result = plan("DietPi", "eink-1a2b3c4d", paths=("/etc/hosts",))
    assert result.changed == ("hostname", "hosts")


def test_plan_is_empty_when_nothing_changes() -> None:
    assert plan("eink-1a2b3c4d", "eink-1a2b3c4d", paths=("/etc/hosts",)).changed == ()


@pytest.mark.parametrize("name", ["", "Eink", "with space", "with_underscore", "-lead", "trail-"])
def test_invalid_hostnames_are_refused(name: str) -> None:
    with pytest.raises(hostname_module.HostnameError):
        plan("DietPi", name)


def test_apply_writes_both_files(tmp_path: Path) -> None:
    write(tmp_path, "etc/hostname", "DietPi\n")
    hosts = write(tmp_path, "etc/hosts", "127.0.0.1\tlocalhost\n::1\tlocalhost ip6-localhost\n")

    apply(
        HostnamePlan(current="DietPi", wanted="eink-1a2b3c4d", changed=("hostname",)), root=tmp_path
    )

    assert (tmp_path / "etc/hostname").read_text().strip() == "eink-1a2b3c4d"
    content = hosts.read_text()
    assert "127.0.1.1\teink-1a2b3c4d" in content
    assert "127.0.0.1\tlocalhost" in content
    assert "ip6-localhost" in content


def test_the_running_name_stays_resolvable_until_the_reboot(tmp_path: Path) -> None:
    """Otherwise every sudo in between warns that the host cannot be resolved."""
    write(tmp_path, "etc/hostname", "DietPi\n")
    hosts = write(tmp_path, "etc/hosts", "127.0.0.1\tlocalhost\n")

    apply(
        HostnamePlan(current="DietPi", wanted="eink-1a2b3c4d", changed=("hostname",)), root=tmp_path
    )

    assert "127.0.1.1\teink-1a2b3c4d DietPi" in hosts.read_text()


def test_apply_replaces_an_old_loopback_entry(tmp_path: Path) -> None:
    write(tmp_path, "etc/hostname", "DietPi\n")
    hosts = write(tmp_path, "etc/hosts", "127.0.0.1\tlocalhost\n127.0.1.1\tDietPi\n")

    apply(
        HostnamePlan(current="DietPi", wanted="eink-1a2b3c4d", changed=("hostname",)), root=tmp_path
    )

    content = hosts.read_text()
    assert "127.0.1.1" in content and content.count("127.0.1.1") == 1
    assert "eink-1a2b3c4d" in content
    # The previous name remains as an alias until the reboot.
    assert content.count("DietPi") == 1


def test_apply_adds_the_loopback_entry_when_missing(tmp_path: Path) -> None:
    write(tmp_path, "etc/hostname", "DietPi\n")
    hosts = write(tmp_path, "etc/hosts", "127.0.0.1\tlocalhost\n")

    apply(
        HostnamePlan(current="DietPi", wanted="eink-1a2b3c4d", changed=("hostname",)), root=tmp_path
    )

    assert "127.0.1.1\teink-1a2b3c4d" in hosts.read_text()


def test_dietpi_record_is_read_but_not_trusted(tmp_path: Path) -> None:
    write(tmp_path, "boot/dietpi.txt", "AUTO_SETUP_NET_HOSTNAME=DietPi\nOTHER=1\n")
    assert hostname_module.dietpi_hostname(root=tmp_path) == "DietPi"
    assert hostname_module.dietpi_hostname(root=Path(tmp_path / "missing")) is None
