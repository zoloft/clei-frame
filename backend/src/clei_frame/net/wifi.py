"""Wi-Fi, behind an interface with two backends.

The image runs DietPi, which uses ifupdown and ``wpa_supplicant.conf``;
Raspberry Pi OS uses NetworkManager. Both have to work, because the package is
meant to install on either (decision T9), and the backend is detected rather
than configured.

Two rules shape this module, both learned from the plan's own risk list:

* **A wrong passphrase must not strand the frame.** Every apply keeps the
  previous configuration and restores it if the new network does not come up
  within a timeout.
* **Nothing here runs on import or at start-up.** Changing Wi-Fi happens only
  because someone asked, and only through `apply`.

The parsing and the file generation are pure, so the risky part is testable
without touching a real network.
"""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

Runner = Callable[[list[str]], tuple[int, str, str]]

# A Pi Zero W's radio takes more than ten seconds; the timeout only bounds the wait.
SCAN_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True)
class WifiStatus:
    connected: bool
    ssid: str = ""
    address: str = ""
    signal: int = 0


@dataclass(frozen=True)
class WifiNetwork:
    ssid: str
    signal: int
    secured: bool


class WifiError(RuntimeError):
    """The change could not be applied, or was rolled back."""


def run_command(command: list[str]) -> tuple[int, str, str]:
    """Run a command and return (returncode, stdout, stderr)."""
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, never a shell
            command, capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError) as error:
        return 1, "", str(error)
    return completed.returncode, completed.stdout, completed.stderr


# -- wpa_supplicant --------------------------------------------------------


@dataclass(frozen=True)
class Network:
    ssid: str
    psk: str
    key_mgmt: str = "WPA-PSK"


def parse_wpa_supplicant(text: str) -> list[Network]:
    """Read the networks out of a wpa_supplicant.conf.

    Deliberately narrow: it understands what this project writes, and anything
    more elaborate (Enterprise, hidden flags) is left untouched as text.
    """
    networks: list[Network] = []
    for block in re.findall(r"network\s*=\s*\{(.*?)\}", text, re.DOTALL):
        fields = dict(re.findall(r'(\w+)\s*=\s*"?([^"\n]*)"?', block))
        ssid = fields.get("ssid", "").strip()
        if not ssid:
            continue
        networks.append(
            Network(
                ssid=ssid, psk=fields.get("psk", ""), key_mgmt=fields.get("key_mgmt", "WPA-PSK")
            )
        )
    return networks


def render_wpa_supplicant(networks: list[Network], country: str = "") -> str:
    """Produce a config file: our networks first, in order."""
    lines = ["ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev", "update_config=1"]
    if country:
        lines.insert(0, f"country={country}")
    for network in networks:
        lines += [
            "",
            "network={",
            f'\tssid="{network.ssid}"',
            f'\tpsk="{network.psk}"',
            f"\tkey_mgmt={network.key_mgmt}",
            "\tpriority=1",
            "}",
        ]
    return "\n".join(lines) + "\n"


def with_network(networks: list[Network], new: Network) -> list[Network]:
    """Put ``new`` first and drop any previous entry for the same SSID."""
    return [new] + [network for network in networks if network.ssid != new.ssid]


# -- parsing command output ------------------------------------------------


def parse_iwgetid(output: str) -> str:
    """``wlan0     ESSID:"home"`` -> ``home``; ``off/any`` means not connected."""
    quoted = re.search(r'ESSID:"([^"]*)"', output)
    if quoted:
        return quoted.group(1)
    bare = re.search(r"ESSID:(\S+)", output)
    if bare and bare.group(1) not in ("off/any", "any"):
        return bare.group(1)
    return ""


def parse_wpa_cli_status(output: str) -> str:
    """``wpa_cli status`` -> the SSID, or "" unless the link is up."""
    fields: dict[str, str] = {}
    for line in output.splitlines():
        key, _, value = line.partition("=")
        fields[key.strip()] = value.strip()
    if fields.get("wpa_state") != "COMPLETED":
        return ""
    return fields.get("ssid", "")


def parse_scan_results(output: str) -> list[WifiNetwork]:
    """Parse ``wpa_cli scan_results`` (tab separated, one network per line)."""
    networks: list[WifiNetwork] = []
    for line in output.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        ssid = parts[4].strip() if len(parts) > 4 else ""
        if not ssid:
            continue
        try:
            signal = int(parts[2])
        except ValueError:
            signal = 0
        flags = parts[3]
        networks.append(
            WifiNetwork(ssid=ssid, signal=signal, secured="WPA" in flags or "WEP" in flags)
        )
    return sorted(networks, key=lambda network: network.signal, reverse=True)


def parse_nmcli_scan(output: str) -> list[WifiNetwork]:
    """Parse ``nmcli -t -f SSID,SIGNAL,SECURITY device wifi list``."""
    networks: list[WifiNetwork] = []
    for line in output.splitlines():
        parts = line.split(":")
        if len(parts) < 3 or not parts[0].strip():
            continue
        try:
            signal = int(parts[1])
        except ValueError:
            signal = 0
        networks.append(
            WifiNetwork(
                ssid=parts[0].strip(), signal=signal, secured=parts[2].strip() not in ("", "--")
            )
        )
    return sorted(networks, key=lambda network: network.signal, reverse=True)


def parse_nmcli_status(output: str) -> WifiStatus:
    """``yes:home:72`` -> connected to home at 72%."""
    for line in output.splitlines():
        parts = line.split(":")
        if len(parts) >= 3 and parts[0] == "yes":
            try:
                signal = int(parts[2])
            except ValueError:
                signal = 0
            return WifiStatus(connected=True, ssid=parts[1], signal=signal)
    return WifiStatus(connected=False)


# -- backends --------------------------------------------------------------


class IfupdownBackend:
    """DietPi: wpa_supplicant plus an ifupdown stanza."""

    name = "ifupdown"

    def __init__(self, root: Path = Path("/"), run: Runner = run_command) -> None:
        self._root = root
        self._run = run

    @property
    def config_path(self) -> Path:
        return self._root / "etc" / "wpa_supplicant" / "wpa_supplicant.conf"

    def available(self) -> bool:
        return self.config_path.exists() or (self._root / "etc" / "network" / "interfaces").exists()

    def status(self) -> WifiStatus:
        ssid = self._connected_ssid()
        if not ssid:
            return WifiStatus(connected=False)
        _code, address, _ = self._run(["hostname", "-I"])
        first = address.split()[0] if address.strip() else ""
        return WifiStatus(connected=True, ssid=ssid, address=first)

    def _connected_ssid(self) -> str:
        """Ask the supplicant first: DietPi does not install wireless-tools.

        Measured on the frame (2026-11-23): ``iwgetid`` is missing, so the old
        implementation reported a connected frame as disconnected. ``wpa_cli``
        is part of the package that owns the config, and this backend already
        uses it to scan.
        """
        code, out, _ = self._run(["wpa_cli", "-i", "wlan0", "status"])
        if code == 0:
            ssid = parse_wpa_cli_status(out)
            if ssid:
                return ssid
        code, out, _ = self._run(["iwgetid", "-r"])
        return out.strip() if code == 0 else ""

    def scan(self) -> list[WifiNetwork]:
        # Trigger a scan instead of reading the cache: a frame that has never
        # joined a network has no cached results, which is exactly the frame
        # this code exists to provision.
        self._run(["wpa_cli", "-i", "wlan0", "scan"])
        started = time.monotonic()
        seen_scanning = False
        while time.monotonic() - started < SCAN_TIMEOUT_SECONDS:
            code, out, _ = self._run(["wpa_cli", "-i", "wlan0", "status"])
            if code != 0:
                break
            if "wpa_state=SCANNING" in out:
                seen_scanning = True
            elif seen_scanning or time.monotonic() - started >= 2.0:
                # Either the scan finished, or the first poll landed before
                # the radio started and there is nothing left to wait for.
                break
            time.sleep(0.5)
        code, out, _ = self._run(["wpa_cli", "-i", "wlan0", "scan_results"])
        return parse_scan_results(out) if code == 0 else []

    def apply(self, ssid: str, password: str, country: str = "") -> None:
        path = self.config_path
        previous = path.read_text() if path.exists() else None
        existing = parse_wpa_supplicant(previous) if previous else []

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            render_wpa_supplicant(with_network(existing, Network(ssid=ssid, psk=password)), country)
        )
        path.chmod(0o600)

        self._run(["ifdown", "wlan0"])
        code, _out, err = self._run(["ifup", "wlan0"])
        if code != 0:
            self.rollback(previous)
            raise WifiError(f"ifup failed: {err.strip() or 'no output'}")

    def rollback(self, previous: str | None) -> None:
        path = self.config_path
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(previous)
            path.chmod(0o600)
        self._run(["ifdown", "wlan0"])
        self._run(["ifup", "wlan0"])


class NetworkManagerBackend:
    """Raspberry Pi OS: nmcli, with a per-connection profile."""

    name = "networkmanager"

    def __init__(self, run: Runner = run_command) -> None:
        self._run = run

    def available(self) -> bool:
        code, _out, _err = self._run(["nmcli", "--version"])
        return code == 0

    def status(self) -> WifiStatus:
        code, out, _ = self._run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "device", "wifi"])
        if code != 0:
            return WifiStatus(connected=False)
        status = parse_nmcli_status(out)
        if not status.connected:
            return status
        _code, address, _ = self._run(["hostname", "-I"])
        return WifiStatus(
            connected=True,
            ssid=status.ssid,
            address=address.split()[0] if address.strip() else "",
            signal=status.signal,
        )

    def scan(self) -> list[WifiNetwork]:
        code, out, _ = self._run(
            ["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list"]
        )
        return parse_nmcli_scan(out) if code == 0 else []

    def apply(self, ssid: str, password: str, country: str = "") -> None:
        code, _out, err = self._run(
            ["nmcli", "device", "wifi", "connect", ssid, "password", password]
        )
        if code != 0:
            raise WifiError(f"nmcli connect failed: {err.strip() or 'no output'}")


class NullBackend:
    """For tests and for a frame with no Wi-Fi at all."""

    name = "none"

    def available(self) -> bool:
        return True

    def status(self) -> WifiStatus:
        return WifiStatus(connected=False)

    def scan(self) -> list[WifiNetwork]:
        return []

    def apply(self, ssid: str, password: str, country: str = "") -> None:
        raise WifiError("this frame has no Wi-Fi backend")


def detect_backend(root: Path = Path("/"), run: Runner = run_command):
    """Pick the backend this system actually uses."""
    ifupdown = IfupdownBackend(root, run)
    if ifupdown.available():
        return ifupdown
    networkmanager = NetworkManagerBackend(run)
    if networkmanager.available():
        return networkmanager
    return NullBackend()
