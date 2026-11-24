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

import hashlib
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

Runner = Callable[[list[str]], tuple[int, str, str]]

INTERFACE = "wlan0"

# A Pi Zero W's radio takes more than ten seconds; the timeout only bounds the wait.
SCAN_TIMEOUT_SECONDS = 20.0

# Association plus DHCP on a Zero W; a wrong passphrase uses all of it.
JOIN_TIMEOUT_SECONDS = 45.0

# What DietPi's own dietpi-network writes for a DHCP Wi-Fi interface. A
# preinstalled image never runs the first-boot service that would create it.
STANZA = f"""\
# Location: /etc/network/interfaces.d/{INTERFACE}.conf
# Written by clei-frame, in the form dietpi-network uses
allow-hotplug {INTERFACE}
iface {INTERFACE} inet dhcp
pre-up iw dev {INTERFACE} set power_save off || true
post-down iw dev {INTERFACE} set power_save on || true
wpa-conf /etc/wpa_supplicant/wpa_supplicant.conf
"""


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


def parse_country(text: str) -> str:
    """The ``country=`` line of a wpa_supplicant.conf, or ""."""
    found = re.search(r"^[ \t]*country=([A-Za-z]{2})[ \t]*$", text, re.MULTILINE)
    return found.group(1).upper() if found else ""


def render_wpa_supplicant(networks: list[Network], country: str = "") -> str:
    """Produce a config file: our networks first, in order."""
    lines = ["ctrl_interface=DIR=/run/wpa_supplicant GROUP=netdev", "update_config=1"]
    if country:
        lines.insert(0, f"country={country}")
    for network in networks:
        lines += ["", "network={", f'\tssid="{network.ssid}"']
        if network.key_mgmt != "NONE":
            # A derived key is 64 hex digits and must not be quoted.
            derived = re.fullmatch(r"[0-9a-fA-F]{64}", network.psk)
            lines.append(f"\tpsk={network.psk}" if derived else f'\tpsk="{network.psk}"')
        lines += [f"\tkey_mgmt={network.key_mgmt}", "\tpriority=1", "}"]
    return "\n".join(lines) + "\n"


def derive_psk(ssid: str, passphrase: str) -> str:
    """The 256-bit key WPA derives from a passphrase, as ``wpa_passphrase`` does.

    Storing the key instead of the passphrase keeps the plain text off the
    card and removes every quoting question from the config file.
    """
    return hashlib.pbkdf2_hmac("sha1", passphrase.encode(), ssid.encode(), 4096, 32).hex()


def make_network(ssid: str, password: str) -> Network:
    """Validate what a client sent and turn it into a config entry.

    A bad entry does not merely fail to join: wpa_supplicant refuses the whole
    file, which would take every other saved network down with it.
    """
    if not ssid or len(ssid.encode()) > 32:
        raise WifiError("the network name must be 1 to 32 bytes long")
    if '"' in ssid or any(ord(character) < 32 for character in ssid):
        raise WifiError("the network name contains a character that cannot be stored")
    if password == "":
        return Network(ssid=ssid, psk="", key_mgmt="NONE")
    if re.fullmatch(r"[0-9a-fA-F]{64}", password):
        return Network(ssid=ssid, psk=password.lower())
    if not 8 <= len(password) <= 63 or any(ord(character) < 32 for character in password):
        raise WifiError("a WPA passphrase is 8 to 63 printable characters")
    return Network(ssid=ssid, psk=derive_psk(ssid, password))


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


def parse_wpa_cli_fields(output: str) -> dict[str, str]:
    """``wpa_cli status`` as a dictionary."""
    fields: dict[str, str] = {}
    for line in output.splitlines():
        key, _, value = line.partition("=")
        fields[key.strip()] = value.strip()
    return fields


def parse_wpa_cli_status(output: str) -> str:
    """``wpa_cli status`` -> the SSID, or "" unless the link is up."""
    fields = parse_wpa_cli_fields(output)
    if fields.get("wpa_state") != "COMPLETED":
        return ""
    return fields.get("ssid", "")


def parse_ip_address(output: str) -> str:
    """``ip -4 -o addr show dev wlan0`` -> the first IPv4 address, or ""."""
    found = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)", output)
    return found.group(1) if found else ""


def strongest(networks: list[WifiNetwork]) -> list[WifiNetwork]:
    """One entry per name, the strongest access point, best signal first."""
    best: dict[str, WifiNetwork] = {}
    for network in networks:
        known = best.get(network.ssid)
        if known is None or network.signal > known.signal:
            best[network.ssid] = network
    return sorted(best.values(), key=lambda network: network.signal, reverse=True)


def parse_iw_scan(output: str) -> list[WifiNetwork]:
    """Parse ``iw dev wlan0 scan``, used when no wpa_supplicant is running.

    Each access point is a block that starts with ``BSS <address>``; the
    fields of interest are indented below it.
    """
    networks: list[WifiNetwork] = []
    for block in re.split(r"^BSS ", output, flags=re.MULTILINE)[1:]:
        name = re.search(r"^\s+SSID: (.*)$", block, re.MULTILINE)
        ssid = name.group(1).strip() if name else ""
        if not ssid or ssid.startswith("\\x00"):
            continue
        level = re.search(r"^\s+signal: (-?\d+(?:\.\d+)?) dBm", block, re.MULTILINE)
        capability = re.search(r"^\s+capability: (.*)$", block, re.MULTILINE)
        secured = bool(
            (capability and "Privacy" in capability.group(1))
            or re.search(r"^\s+(RSN|WPA):", block, re.MULTILINE)
        )
        networks.append(
            WifiNetwork(
                ssid=ssid, signal=round(float(level.group(1))) if level else 0, secured=secured
            )
        )
    return strongest(networks)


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
    return strongest(networks)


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
    """DietPi: wpa_supplicant plus an ifupdown stanza.

    Three things here were learned on a freshly flashed card (2026-11-24),
    where nothing had configured Wi-Fi before:

    * the ``wlan0`` stanza does not exist until someone writes it, because
      DietPi does that in the first-boot service a preinstalled image skips;
    * no wpa_supplicant is running before the first join, so scanning has to
      work without one;
    * the interface is brought up through its systemd unit, never by running
      ``ifup`` from here: the supplicant and the DHCP client would otherwise
      live in the daemon's control group and die with it on every restart.
    """

    name = "ifupdown"

    def __init__(
        self,
        root: Path = Path("/"),
        run: Runner = run_command,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._root = root
        self._run = run
        self._sleep = sleep
        self._clock = clock

    @property
    def config_path(self) -> Path:
        return self._root / "etc" / "wpa_supplicant" / "wpa_supplicant.conf"

    @property
    def interfaces_path(self) -> Path:
        return self._root / "etc" / "network" / "interfaces"

    @property
    def stanza_path(self) -> Path:
        return self._root / "etc" / "network" / "interfaces.d" / f"{INTERFACE}.conf"

    def available(self) -> bool:
        return self.config_path.exists() or self.interfaces_path.exists()

    # -- reading ---------------------------------------------------------------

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
        code, out, _ = self._run(["wpa_cli", "-i", INTERFACE, "status"])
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
        code, _out, _ = self._run(["wpa_cli", "-i", INTERFACE, "scan"])
        if code != 0:
            return self._scan_without_supplicant()

        started = self._clock()
        seen_scanning = False
        while self._clock() - started < SCAN_TIMEOUT_SECONDS:
            code, out, _ = self._run(["wpa_cli", "-i", INTERFACE, "status"])
            if code != 0:
                break
            if "wpa_state=SCANNING" in out:
                seen_scanning = True
            elif seen_scanning or self._clock() - started >= 2.0:
                # Either the scan finished, or the first poll landed before
                # the radio started and there is nothing left to wait for.
                break
            self._sleep(0.5)
        code, out, _ = self._run(["wpa_cli", "-i", INTERFACE, "scan_results"])
        return parse_scan_results(out) if code == 0 else []

    def _scan_without_supplicant(self) -> list[WifiNetwork]:
        """Scan with ``iw``: before the first join there is no supplicant."""
        self._run(["ip", "link", "set", INTERFACE, "up"])
        for _ in range(3):
            code, out, _ = self._run(["iw", "dev", INTERFACE, "scan"])
            if code == 0:
                return parse_iw_scan(out)
            # "Device or resource busy" while the driver finishes a scan.
            self._sleep(2.0)
        return []

    # -- the interface definition ----------------------------------------------

    def _declaration(self) -> str:
        """The file that declares the interface, as text, or ""."""
        for path in (self.stanza_path, self.interfaces_path):
            if not path.exists():
                continue
            text = path.read_text()
            if re.search(rf"^[ \t]*iface[ \t]+{INTERFACE}[ \t]", text, re.MULTILINE):
                return text
        return ""

    def ensure_interface(self) -> bool:
        """Declare the interface if nothing has. Returns whether it was written."""
        if self._declaration():
            return False
        self.stanza_path.parent.mkdir(parents=True, exist_ok=True)
        self.stanza_path.write_text(STANZA)
        main = self.interfaces_path.read_text() if self.interfaces_path.exists() else ""
        if not re.search(r"^[ \t]*source(-directory)?[ \t]+\S*interfaces\.d", main, re.MULTILINE):
            self.interfaces_path.parent.mkdir(parents=True, exist_ok=True)
            self.interfaces_path.write_text(main.rstrip("\n") + "\nsource interfaces.d/*\n")
        return True

    def _hotplug(self) -> bool:
        return bool(
            re.search(
                rf"^[ \t]*allow-hotplug[ \t]+{INTERFACE}\b", self._declaration(), re.MULTILINE
            )
        )

    def _stop(self) -> None:
        """Take the interface down, including a join that is still trying."""
        if self._hotplug():
            # Stopping the unit also ends an ifup that is still waiting for
            # DHCP, together with its supplicant.
            self._run(["systemctl", "stop", f"ifup@{INTERFACE}.service"])
        self._run(["ifdown", "--force", INTERFACE])

    def _restart(self) -> None:
        """Bring the interface up again through systemd, without waiting.

        The outcome is read from the supplicant afterwards; this only queues
        the work, in the unit that owns the interface.
        """
        self._stop()
        unit = f"ifup@{INTERFACE}.service" if self._hotplug() else "networking.service"
        self._run(["systemctl", "--no-block", "restart", unit])

    # -- joining ---------------------------------------------------------------

    def apply(self, ssid: str, password: str, country: str = "") -> None:
        network = make_network(ssid, password)
        if not (self._root / "sys" / "class" / "net" / INTERFACE).exists():
            raise WifiError(f"there is no {INTERFACE} interface; is the radio disabled?")

        path = self.config_path
        previous = path.read_text() if path.exists() else None
        existing = parse_wpa_supplicant(previous) if previous else []

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            render_wpa_supplicant(
                with_network(existing, network),
                country.upper() or (parse_country(previous) if previous else ""),
            )
        )
        path.chmod(0o600)
        created = self.ensure_interface()

        self._restart()
        joined, reason = self._wait_for_link(ssid)
        if not joined:
            self.rollback(previous, remove_interface=created)
            raise WifiError(reason)

    def _wait_for_link(self, ssid: str) -> tuple[bool, str]:
        """Wait until the supplicant is on ``ssid`` and the interface has an address."""
        deadline = self._clock() + JOIN_TIMEOUT_SECONDS
        states: list[str] = []
        while self._clock() < deadline:
            code, out, _ = self._run(["wpa_cli", "-i", INTERFACE, "status"])
            if code == 0:
                fields = parse_wpa_cli_fields(out)
                state = fields.get("wpa_state", "")
                if state and (not states or states[-1] != state):
                    states.append(state)
                if state == "COMPLETED" and fields.get("ssid") == ssid:
                    _code, addresses, _ = self._run(
                        ["ip", "-4", "-o", "addr", "show", "dev", INTERFACE]
                    )
                    if parse_ip_address(addresses):
                        return True, ""
            self._sleep(1.0)

        if "COMPLETED" in states:
            return False, "joined the network but got no address from it (DHCP)"
        if "4WAY_HANDSHAKE" in states:
            return False, "the access point refused the passphrase"
        if not states:
            return False, "wpa_supplicant did not start"
        return False, f"the network was not found or is out of range (last state {states[-1]})"

    def rollback(self, previous: str | None, *, remove_interface: bool = False) -> None:
        # Down first, while the stanza still exists for ifdown to read.
        self._stop()

        path = self.config_path
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(previous)
            path.chmod(0o600)

        if remove_interface:
            # Without a network to join, the stanza would only make every boot
            # wait for a DHCP answer that cannot come.
            self.stanza_path.unlink(missing_ok=True)
        elif previous and parse_wpa_supplicant(previous):
            self._restart()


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
