"""The image's SSH opt-in, tested against a temporary root.

The rule is simple and worth pinning: no file on the boot partition, no SSH;
with the file, host keys and authorise keys are installed and the server is
started. Password logins are disabled in the image itself, so this script only
has to decide whether the key-only door exists.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "image"
    / "rootfs"
    / "usr"
    / "lib"
    / "clei-frame"
    / "ssh-opt-in"
)


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / "boot" / "firmware").mkdir(parents=True)
    return root


def make_fakes(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A systemctl that records calls and a dropbearkey that writes a file."""
    binaries = tmp_path / "bin"
    binaries.mkdir()
    calls = tmp_path / "calls"

    systemctl = binaries / "systemctl"
    systemctl.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\n')
    systemctl.chmod(0o755)

    dropbearkey = binaries / "dropbearkey"
    dropbearkey.write_text(
        "#!/bin/sh\n"
        "path=\n"
        "while [ $# -gt 0 ]; do\n"
        "    case $1 in -f) path=$2; shift 2 ;; *) shift ;; esac\n"
        "done\n"
        'printf key > "$path"\n'
    )
    dropbearkey.chmod(0o755)
    return calls, systemctl, dropbearkey


def run(root: Path, systemctl: Path, dropbearkey: Path) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        "CLEI_FRAME_SSH_ROOT": str(root),
        "CLEI_FRAME_SYSTEMCTL": str(systemctl),
        "CLEI_FRAME_DROPBEARKEY": str(dropbearkey),
    }
    return subprocess.run(  # noqa: S603
        [str(SCRIPT)], capture_output=True, text=True, env=environment, check=False
    )


def test_without_the_file_ssh_stays_off(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    calls, systemctl, dropbearkey = make_fakes(tmp_path)

    result = run(root, systemctl, dropbearkey)

    assert result.returncode == 0
    assert "--no-block disable --now dropbear.service" in calls.read_text()
    assert not (root / "etc" / "dropbear").exists()


def test_the_file_turns_ssh_on_with_keys_and_no_password(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    (root / "boot" / "firmware" / "ssh").touch()
    (root / "boot" / "firmware" / "authorized_keys").write_text("ssh-ed25519 AAAA test@host\n")
    calls, systemctl, dropbearkey = make_fakes(tmp_path)

    result = run(root, systemctl, dropbearkey)

    assert result.returncode == 0, result.stderr
    for kind in ("rsa", "ecdsa", "ed25519"):
        key = root / "etc" / "dropbear" / f"dropbear_{kind}_host_key"
        assert key.read_text() == "key"

    authorized = root / "root" / ".ssh" / "authorized_keys"
    assert authorized.read_text() == "ssh-ed25519 AAAA test@host\n"
    assert stat.S_IMODE(authorized.stat().st_mode) == 0o600

    logged = calls.read_text()
    assert "enable dropbear.service" in logged
    assert "--no-block start dropbear.service" in logged
    assert "disable" not in logged
    assert "key authentication only" in result.stdout


def test_existing_host_keys_are_not_replaced(tmp_path: Path) -> None:
    """The identity of a device must survive reboots."""
    root = make_root(tmp_path)
    (root / "boot" / "firmware" / "ssh").touch()
    keys = root / "etc" / "dropbear"
    keys.mkdir(parents=True)
    (keys / "dropbear_ed25519_host_key").write_text("already here")
    _calls, systemctl, dropbearkey = make_fakes(tmp_path)

    run(root, systemctl, dropbearkey)

    assert (keys / "dropbear_ed25519_host_key").read_text() == "already here"


def test_enabling_without_a_key_still_does_not_allow_passwords(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    (root / "boot" / "firmware" / "ssh").touch()
    _calls, systemctl, dropbearkey = make_fakes(tmp_path)

    result = run(root, systemctl, dropbearkey)

    assert result.returncode == 0
    assert "nobody can log in" in result.stderr
    assert not (root / "root" / ".ssh" / "authorized_keys").exists()


def test_removing_the_file_turns_ssh_off_again(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    marker = root / "boot" / "firmware" / "ssh"
    marker.touch()
    calls, systemctl, dropbearkey = make_fakes(tmp_path)
    run(root, systemctl, dropbearkey)

    marker.unlink()
    run(root, systemctl, dropbearkey)

    assert "--no-block disable --now dropbear.service" in calls.read_text().splitlines()[-1]
