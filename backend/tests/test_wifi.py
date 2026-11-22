"""Wi-Fi: parsing, file generation and rollback, without a real network."""

from __future__ import annotations

from pathlib import Path

import pytest

from clei_frame.net.wifi import (
    IfupdownBackend,
    Network,
    NetworkManagerBackend,
    NullBackend,
    WifiError,
    detect_backend,
    parse_iwgetid,
    parse_nmcli_scan,
    parse_nmcli_status,
    parse_scan_results,
    parse_wpa_supplicant,
    render_wpa_supplicant,
    with_network,
)

CONFIG = """\
ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev
update_config=1

network={
\tssid="home"
\tpsk="secret"
\tkey_mgmt=WPA-PSK
}

network={
\tssid="cafe"
\tpsk=""
\tkey_mgmt=NONE
}
"""


def test_parse_reads_ssid_and_psk() -> None:
    networks = parse_wpa_supplicant(CONFIG)
    assert [network.ssid for network in networks] == ["home", "cafe"]
    assert networks[0].psk == "secret"
    assert networks[1].key_mgmt == "NONE"


def test_render_round_trips() -> None:
    networks = parse_wpa_supplicant(CONFIG)
    rendered = render_wpa_supplicant(networks, country="DE")

    assert rendered.startswith("country=DE")
    again = parse_wpa_supplicant(rendered)
    assert [(n.ssid, n.psk) for n in again] == [("home", "secret"), ("cafe", "")]


def test_a_new_network_goes_first_and_replaces_the_old_entry() -> None:
    networks = [Network("home", "old"), Network("cafe", "x")]
    updated = with_network(networks, Network("home", "new"))

    assert [network.ssid for network in updated] == ["home", "cafe"]
    assert updated[0].psk == "new"


def test_iwgetid_parsing() -> None:
    assert parse_iwgetid('wlan0     ESSID:"home"') == "home"
    assert parse_iwgetid("wlan0     ESSID:home") == "home"
    assert parse_iwgetid("wlan0     ESSID:off/any") == "", "not connected"
    assert parse_iwgetid("") == ""


def test_scan_results_are_sorted_by_signal() -> None:
    output = (
        "bssid / frequency / signal level / flags / ssid\n"
        "aa:bb:cc:dd:ee:ff\t2412\t-70\t[WPA2-PSK-CCMP]\tcafe\n"
        "11:22:33:44:55:66\t2437\t-40\t[WPA2-PSK-CCMP]\thome\n"
        "11:22:33:44:55:67\t2412\t-60\t\topen\n"
    )
    networks = parse_scan_results(output)

    assert [network.ssid for network in networks] == ["home", "open", "cafe"]
    assert networks[0].secured is True
    assert networks[1].secured is False


def test_nmcli_scan_parsing() -> None:
    output = "home:72:WPA2\ncafe:40:WPA2\nopen:20:\n"
    networks = parse_nmcli_scan(output)

    assert [network.ssid for network in networks] == ["home", "cafe", "open"]
    assert networks[0].signal == 72
    assert networks[2].secured is False


def test_nmcli_status_parsing() -> None:
    assert parse_nmcli_status("no:other:10\nyes:home:72\n").ssid == "home"
    assert parse_nmcli_status("no:other:10\n").connected is False


def write_config(root: Path, text: str) -> Path:
    path = root / "etc" / "wpa_supplicant" / "wpa_supplicant.conf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class RecordingRunner:
    """Stands in for subprocess, recording what would have run."""

    def __init__(self, responses: dict[str, tuple[int, str, str]] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.responses = responses or {}

    def __call__(self, command: list[str]) -> tuple[int, str, str]:
        self.calls.append(command)
        return self.responses.get(command[0], (0, "", ""))


def test_ifupdown_detection(tmp_path: Path) -> None:
    write_config(tmp_path, CONFIG)
    assert isinstance(detect_backend(tmp_path, RecordingRunner()), IfupdownBackend)


def test_null_backend_when_nothing_is_there(tmp_path: Path) -> None:
    runner = RecordingRunner({"nmcli": (127, "", "not found")})
    assert isinstance(detect_backend(tmp_path, runner), NullBackend)


def test_networkmanager_when_nmcli_answers(tmp_path: Path) -> None:
    runner = RecordingRunner({"nmcli": (0, "1.44", "")})
    assert isinstance(detect_backend(tmp_path, runner), NetworkManagerBackend)


def test_apply_writes_the_new_network_first(tmp_path: Path) -> None:
    path = write_config(tmp_path, CONFIG)
    runner = RecordingRunner()
    backend = IfupdownBackend(tmp_path, runner)

    backend.apply("home", "newpass", country="DE")

    content = path.read_text()
    assert "country=DE" in content
    assert 'ssid="home"' in content
    assert "newpass" in content
    assert content.index('ssid="home"') < content.index('ssid="cafe"')
    assert ["ifdown", "wlan0"] in runner.calls
    assert ["ifup", "wlan0"] in runner.calls


def test_a_failed_apply_restores_the_previous_config(tmp_path: Path) -> None:
    path = write_config(tmp_path, CONFIG)

    class FailingIfup(RecordingRunner):
        def __call__(self, command: list[str]) -> tuple[int, str, str]:
            if command[:2] == ["ifup", "wlan0"] and not self.calls.count(["ifup", "wlan0"]) > 0:
                self.calls.append(command)
                return 1, "", "no carrier"
            return super().__call__(command)

    backend = IfupdownBackend(tmp_path, FailingIfup())

    with pytest.raises(WifiError, match="ifup failed"):
        backend.apply("home", "newpass")

    assert path.read_text() == CONFIG, "the old configuration must be back"


def test_the_config_file_is_not_world_readable(tmp_path: Path) -> None:
    path = write_config(tmp_path, CONFIG)
    backend = IfupdownBackend(tmp_path, RecordingRunner())

    backend.apply("home", "newpass")

    assert path.stat().st_mode & 0o077 == 0
