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
    derive_psk,
    detect_backend,
    parse_iw_scan,
    parse_iwgetid,
    parse_nmcli_scan,
    parse_nmcli_status,
    parse_scan_results,
    parse_wpa_cli_status,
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


def test_wpa_cli_status_parsing() -> None:
    assert parse_wpa_cli_status("wpa_state=COMPLETED\nssid=home\n") == "home"
    assert parse_wpa_cli_status("wpa_state=SCANNING\nssid=home\n") == "", "not up yet"
    assert parse_wpa_cli_status("wpa_state=DISCONNECTED\n") == ""


def test_a_connected_frame_is_not_reported_as_disconnected(tmp_path: Path) -> None:
    """The regression measured on the frame: iwgetid is not installed there."""
    write_config(tmp_path, CONFIG)
    runner = RecordingRunner(
        {
            "wpa_cli": (0, "wpa_state=COMPLETED\nssid=Lord of the Ping\n", ""),
            "iwgetid": (127, "", "command not found"),
            "hostname": (0, "192.168.1.71 2a02:168::1\n", ""),
        }
    )

    status = IfupdownBackend(tmp_path, runner).status()

    assert status.connected is True
    assert status.ssid == "Lord of the Ping"
    assert status.address == "192.168.1.71"


def test_status_falls_back_to_iwgetid(tmp_path: Path) -> None:
    write_config(tmp_path, CONFIG)
    runner = RecordingRunner(
        {
            "wpa_cli": (1, "", "ctrl interface unavailable"),
            "iwgetid": (0, "home\n", ""),
            "hostname": (0, "10.0.0.5\n", ""),
        }
    )

    status = IfupdownBackend(tmp_path, runner).status()

    assert (status.connected, status.ssid) == (True, "home")


def test_scanning_asks_the_radio_instead_of_reading_the_cache(tmp_path: Path) -> None:
    """A frame that never joined a network has an empty cache to read."""
    write_config(tmp_path, CONFIG)
    runner = RecordingRunner(
        {"wpa_cli": (0, "bssid / frequency / signal level / flags / ssid\n", "")}
    )

    IfupdownBackend(tmp_path, runner).scan()

    commands = [call[3] for call in runner.calls if call[:2] == ["wpa_cli", "-i"]]
    assert commands[0] == "scan", "the cache alone is not a scan"
    assert commands[-1] == "scan_results"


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


# -- joining, on a card nothing has configured -------------------------------

FRESH_INTERFACES = """\
# Location: /etc/network/interfaces
# Network settings can be changed via dietpi-network.

# Drop-in configs
source interfaces.d/*
"""

FRESH_SUPPLICANT = """\
# WiFi country code, set here in case the access point does send one
country=GB
ctrl_interface=DIR=/run/wpa_supplicant GROUP=netdev
update_config=1
"""


class Clock:
    """Time that only passes when something sleeps."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeRadio(RecordingRunner):
    """A system whose supplicant goes through ``states`` and then stays put."""

    def __init__(
        self, states: list[str], ssid: str = "home", address: str = "192.168.1.50"
    ) -> None:
        super().__init__()
        self.states = states
        self.ssid = ssid
        self.address = address
        self.polls = 0

    def __call__(self, command: list[str]) -> tuple[int, str, str]:
        self.calls.append(command)
        if command[:4] == ["wpa_cli", "-i", "wlan0", "status"]:
            if not self.states:
                return 1, "", "Failed to connect to non-global ctrl_ifname"
            state = self.states[min(self.polls, len(self.states) - 1)]
            self.polls += 1
            return 0, f"wpa_state={state}\nssid={self.ssid}\n", ""
        if command[0] == "ip" and "addr" in command:
            line = f"3: wlan0    inet {self.address}/24 brd 192.168.1.255 scope global wlan0\n"
            return 0, line if self.address else "", ""
        return 0, "", ""


def fresh_card(root: Path, supplicant: str = FRESH_SUPPLICANT) -> Path:
    """The network files of a flashed image that has never had Wi-Fi."""
    interfaces = root / "etc" / "network" / "interfaces"
    interfaces.parent.mkdir(parents=True)
    interfaces.write_text(FRESH_INTERFACES)
    (root / "sys" / "class" / "net" / "wlan0").mkdir(parents=True)
    return write_config(root, supplicant)


def backend_on(root: Path, radio: FakeRadio) -> IfupdownBackend:
    clock = Clock()
    return IfupdownBackend(root, radio, sleep=clock.sleep, clock=clock)


def test_the_derived_key_matches_the_standard_vector() -> None:
    """IEEE 802.11i, annex H.4: passphrase "password", SSID "IEEE"."""
    assert (
        derive_psk("IEEE", "password")
        == "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e"
    )


def test_joining_a_fresh_card_declares_the_interface(tmp_path: Path) -> None:
    """The failure on the first flashed card: ``ifup: unknown interface wlan0``."""
    fresh_card(tmp_path)
    radio = FakeRadio(["SCANNING", "ASSOCIATING", "COMPLETED"])

    backend_on(tmp_path, radio).apply("home", "correct horse", country="DE")

    stanza = (tmp_path / "etc" / "network" / "interfaces.d" / "wlan0.conf").read_text()
    assert "allow-hotplug wlan0" in stanza
    assert "iface wlan0 inet dhcp" in stanza
    assert "wpa-conf /etc/wpa_supplicant/wpa_supplicant.conf" in stanza


def test_the_interface_comes_up_in_its_own_unit(tmp_path: Path) -> None:
    """Never ``ifup`` from the daemon: its children would die with the daemon."""
    fresh_card(tmp_path)
    radio = FakeRadio(["COMPLETED"])

    backend_on(tmp_path, radio).apply("home", "correct horse")

    assert ["systemctl", "--no-block", "restart", "ifup@wlan0.service"] in radio.calls
    assert not [call for call in radio.calls if call[0] == "ifup"]


def test_the_passphrase_is_not_stored(tmp_path: Path) -> None:
    path = fresh_card(tmp_path)
    radio = FakeRadio(["COMPLETED"])

    backend_on(tmp_path, radio).apply("home", "correct horse", country="de")

    content = path.read_text()
    assert "correct horse" not in content
    assert f"psk={derive_psk('home', 'correct horse')}" in content
    assert content.startswith("country=DE")
    assert path.stat().st_mode & 0o077 == 0


def test_the_country_already_on_the_card_is_kept(tmp_path: Path) -> None:
    path = fresh_card(tmp_path)

    backend_on(tmp_path, FakeRadio(["COMPLETED"])).apply("home", "correct horse")

    assert path.read_text().startswith("country=GB")


def test_a_new_network_goes_before_the_saved_ones(tmp_path: Path) -> None:
    path = fresh_card(tmp_path, CONFIG)

    backend_on(tmp_path, FakeRadio(["COMPLETED"])).apply("home", "newpassword")

    content = path.read_text()
    assert content.index('ssid="home"') < content.index('ssid="cafe"')
    assert content.count('ssid="home"') == 1
    assert 'psk="secret"' not in content


def test_a_wrong_passphrase_is_reported_and_undone(tmp_path: Path) -> None:
    path = fresh_card(tmp_path)
    radio = FakeRadio(["SCANNING", "ASSOCIATING", "4WAY_HANDSHAKE", "DISCONNECTED", "SCANNING"])

    with pytest.raises(WifiError, match="refused the passphrase"):
        backend_on(tmp_path, radio).apply("home", "wrong password")

    assert path.read_text() == FRESH_SUPPLICANT, "the old configuration must be back"
    assert not (tmp_path / "etc" / "network" / "interfaces.d" / "wlan0.conf").exists(), (
        "a stanza with no network would make every boot wait for DHCP"
    )
    assert ["systemctl", "stop", "ifup@wlan0.service"] in radio.calls


def test_a_network_that_is_not_there_is_reported(tmp_path: Path) -> None:
    fresh_card(tmp_path)

    with pytest.raises(WifiError, match="not found or is out of range"):
        backend_on(tmp_path, FakeRadio(["SCANNING"])).apply("nowhere", "some password")


def test_joined_without_an_address_is_reported(tmp_path: Path) -> None:
    fresh_card(tmp_path)

    with pytest.raises(WifiError, match="no address"):
        backend_on(tmp_path, FakeRadio(["COMPLETED"], address="")).apply("home", "correct horse")


def test_a_failed_change_goes_back_to_the_network_that_worked(tmp_path: Path) -> None:
    """A frame that was online must not be stranded by a typo."""
    path = fresh_card(tmp_path, CONFIG)
    stanza = tmp_path / "etc" / "network" / "interfaces.d" / "wlan0.conf"
    stanza.parent.mkdir()
    stanza.write_text("allow-hotplug wlan0\niface wlan0 inet dhcp\n")
    radio = FakeRadio(["SCANNING"], ssid="other")

    with pytest.raises(WifiError):
        backend_on(tmp_path, radio).apply("other", "some password")

    assert path.read_text() == CONFIG
    assert stanza.exists(), "the stanza was not ours to remove"
    restarts = [call for call in radio.calls if call[:3] == ["systemctl", "--no-block", "restart"]]
    assert len(restarts) == 2, "once for the attempt, once to go back"


def test_an_existing_declaration_is_left_alone(tmp_path: Path) -> None:
    fresh_card(tmp_path)
    interfaces = tmp_path / "etc" / "network" / "interfaces"
    interfaces.write_text("auto wlan0\niface wlan0 inet dhcp\n")
    radio = FakeRadio(["COMPLETED"])

    backend_on(tmp_path, radio).apply("home", "correct horse")

    assert not (tmp_path / "etc" / "network" / "interfaces.d" / "wlan0.conf").exists()
    assert ["systemctl", "--no-block", "restart", "networking.service"] in radio.calls


def test_a_frame_without_a_radio_says_so(tmp_path: Path) -> None:
    write_config(tmp_path, FRESH_SUPPLICANT)

    with pytest.raises(WifiError, match="no wlan0 interface"):
        backend_on(tmp_path, FakeRadio(["COMPLETED"])).apply("home", "correct horse")


@pytest.mark.parametrize(
    ("ssid", "password", "message"),
    [
        ("home", "short", "8 to 63"),
        ("home", "x" * 64, "8 to 63"),
        ("home", "line\nbreak!", "8 to 63"),
        ('ho"me', "correct horse", "cannot be stored"),
        ("", "correct horse", "1 to 32"),
        ("x" * 33, "correct horse", "1 to 32"),
    ],
)
def test_input_that_would_break_the_config_is_refused(
    tmp_path: Path, ssid: str, password: str, message: str
) -> None:
    """wpa_supplicant rejects the whole file, saved networks included."""
    path = fresh_card(tmp_path)

    with pytest.raises(WifiError, match=message):
        backend_on(tmp_path, FakeRadio(["COMPLETED"])).apply(ssid, password)

    assert path.read_text() == FRESH_SUPPLICANT


def test_an_open_network_has_no_key(tmp_path: Path) -> None:
    path = fresh_card(tmp_path)

    backend_on(tmp_path, FakeRadio(["COMPLETED"], ssid="cafe")).apply("cafe", "")

    content = path.read_text()
    assert "key_mgmt=NONE" in content
    assert "psk" not in content


# -- scanning before the first join ------------------------------------------

IW_SCAN = """\
BSS 74:83:c2:84:08:3f(on wlan0)
\tlast seen: 1234.567s [boottime]
\tfreq: 2462
\tcapability: ESS Privacy ShortSlotTime RadioMeasure (0x1411)
\tsignal: -32.00 dBm
\tSSID: Lord of the Ping
\tRSN:\t * Version: 1
BSS 74:83:c2:84:08:40(on wlan0)
\tfreq: 5180
\tcapability: ESS Privacy (0x0011)
\tsignal: -61.00 dBm
\tSSID: Lord of the Ping
BSS aa:bb:cc:dd:ee:ff(on wlan0)
\tfreq: 2412
\tcapability: ESS ShortSlotTime (0x0401)
\tsignal: -70.00 dBm
\tSSID: Cafe Guest
BSS 11:22:33:44:55:66(on wlan0)
\tfreq: 2437
\tcapability: ESS Privacy (0x0011)
\tsignal: -80.00 dBm
\tSSID: \\x00\\x00\\x00\\x00
"""


def test_iw_scan_parsing() -> None:
    networks = parse_iw_scan(IW_SCAN)

    assert [(n.ssid, n.signal, n.secured) for n in networks] == [
        ("Lord of the Ping", -32, True),
        ("Cafe Guest", -70, False),
    ], "one entry per name, strongest first, hidden networks left out"


def test_scanning_works_before_any_supplicant_runs(tmp_path: Path) -> None:
    """A fresh frame has no wpa_supplicant: it starts with the first join."""
    fresh_card(tmp_path)

    class NoSupplicant(RecordingRunner):
        def __call__(self, command: list[str]) -> tuple[int, str, str]:
            self.calls.append(command)
            if command[0] == "wpa_cli":
                return 255, "", "Failed to connect to non-global ctrl_ifname: wlan0"
            if command[:2] == ["iw", "dev"]:
                return 0, IW_SCAN, ""
            return 0, "", ""

    radio = NoSupplicant()
    clock = Clock()

    networks = IfupdownBackend(tmp_path, radio, sleep=clock.sleep, clock=clock).scan()

    assert [network.ssid for network in networks] == ["Lord of the Ping", "Cafe Guest"]
    assert ["ip", "link", "set", "wlan0", "up"] in radio.calls
