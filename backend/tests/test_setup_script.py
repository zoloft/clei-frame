"""The boot-configuration helper, tested against a file in a temp directory.

A bug in here can leave a frame that will not boot, so the interesting cases
are: never duplicate a line, be idempotent, and never truncate the file.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "debian" / "clei-frame-setup"

DIETPI = """\
# DietPi defaults
dtparam=audio=off
dtparam=i2c_arm=on
dtparam=spi=on
enable_uart=0
dtoverlay=i2c1
dtoverlay=spi0-0cs
"""

BARE = """\
dtparam=audio=off
# no SPI, no I2C
"""

REQUIRED = ["dtparam=spi=on", "dtparam=i2c_arm=on", "dtoverlay=spi0-0cs"]


def run(config: Path, *args: str) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, "CLEI_FRAME_SETUP_CONFIG": str(config)}
    return subprocess.run(  # noqa: S603
        [str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )


def counts(text: str, line: str) -> int:
    return sum(1 for entry in text.splitlines() if entry.strip() == line)


@pytest.fixture
def dietpi_config(tmp_path: Path) -> Path:
    path = tmp_path / "config.txt"
    path.write_text(DIETPI)
    return path


@pytest.fixture
def bare_config(tmp_path: Path) -> Path:
    path = tmp_path / "config.txt"
    path.write_text(BARE)
    return path


def test_dietpi_config_is_already_complete(dietpi_config: Path) -> None:
    """The lines DietPi already sets must not be duplicated."""
    result = run(dietpi_config, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "complete" in result.stdout


def test_apply_does_not_duplicate_existing_lines(dietpi_config: Path) -> None:
    run(dietpi_config, "--apply")

    text = dietpi_config.read_text()
    for line in REQUIRED:
        assert counts(text, line) == 1, f"{line} appears {counts(text, line)} times"


def test_apply_adds_what_is_missing(bare_config: Path) -> None:
    result = run(bare_config, "--apply")

    assert result.returncode == 0
    text = bare_config.read_text()
    for line in REQUIRED:
        assert counts(text, line) == 1, line
    assert "# BEGIN clei-frame" in text
    assert "reboot" in result.stdout


def test_apply_is_idempotent(bare_config: Path) -> None:
    run(bare_config, "--apply")
    first = bare_config.read_text()

    result = run(bare_config, "--apply")

    assert bare_config.read_text() == first
    assert "already complete" in result.stdout


def test_check_reports_what_is_missing(bare_config: Path) -> None:
    result = run(bare_config, "--check")

    assert result.returncode == 1
    for line in REQUIRED:
        assert line in result.stdout


def test_revert_removes_only_the_block(bare_config: Path) -> None:
    run(bare_config, "--apply")
    assert "# BEGIN clei-frame" in bare_config.read_text()

    run(bare_config, "--revert")

    text = bare_config.read_text()
    assert "# BEGIN clei-frame" not in text
    assert "dtparam=audio=off" in text, "the rest of the file must survive"
    assert "no SPI, no I2C" in text


def test_revert_keeps_the_file_that_was_not_ours(dietpi_config: Path) -> None:
    """A revert with no block must be a no-op, not an empty file."""
    result = run(dietpi_config, "--revert")

    assert dietpi_config.read_text() == DIETPI
    assert "nothing to remove" in result.stdout
    assert result.returncode == 0


def test_missing_file_is_not_an_error(tmp_path: Path) -> None:
    result = run(tmp_path / "does-not-exist.txt", "--check")
    assert result.returncode == 0


def test_unknown_argument_is_refused(dietpi_config: Path) -> None:
    assert run(dietpi_config, "--nonsense").returncode == 2


def test_an_image_build_can_assume_a_witty_pi(bare_config: Path) -> None:
    """No board to probe at build time; the image is for a frame, so it says so."""
    environment = {
        **os.environ,
        "CLEI_FRAME_SETUP_CONFIG": str(bare_config),
        "CLEI_FRAME_ASSUME_WITTYPI": "1",
    }

    result = subprocess.run(  # noqa: S603
        [str(SCRIPT), "--apply"],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    overlay = "dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on"
    assert counts(bare_config.read_text(), overlay) == 1


def test_adding_the_witty_pi_keeps_the_other_lines(bare_config: Path) -> None:
    """Regression: the second apply must not drop what the first one wrote.

    A frame installed without the board gets the base lines; once the board is
    detected, the same block is rebuilt. Treating lines inside the old block as
    "already present" dropped the SPI and I2C lines, which would leave a panel
    that no longer works after a re-run.
    """
    run(bare_config, "--apply")
    environment = {
        **os.environ,
        "CLEI_FRAME_SETUP_CONFIG": str(bare_config),
        "CLEI_FRAME_ASSUME_WITTYPI": "1",
    }
    subprocess.run(  # noqa: S603
        [str(SCRIPT), "--apply"], capture_output=True, text=True, env=environment, check=False
    )

    text = bare_config.read_text()
    for line in (*REQUIRED, "dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on"):
        assert counts(text, line) == 1, f"{line} appears {counts(text, line)} times"


def test_a_probe_that_finds_nothing_does_not_remove_the_witty_pi_line(bare_config: Path) -> None:
    """Regression, found on a flashed card: a reinstall dropped the line.

    The image is built with the Witty Pi assumed. On the frame the package's
    install step probed I2C, found no device node, and rebuilt the block
    without the overlay that stops the power board cutting power at boot.
    """
    overlay = "dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on"
    assumed = {
        **os.environ,
        "CLEI_FRAME_SETUP_CONFIG": str(bare_config),
        "CLEI_FRAME_ASSUME_WITTYPI": "1",
    }
    subprocess.run([str(SCRIPT), "--apply"], capture_output=True, env=assumed, check=False)  # noqa: S603
    before = bare_config.read_text()
    assert counts(before, overlay) == 1

    # The same command without the assumption, on a machine with no board.
    result = run(bare_config, "--apply")

    assert bare_config.read_text() == before
    assert "already complete" in result.stdout
    assert run(bare_config, "--check").returncode == 0


def test_revert_still_removes_the_witty_pi_line(bare_config: Path) -> None:
    assumed = {
        **os.environ,
        "CLEI_FRAME_SETUP_CONFIG": str(bare_config),
        "CLEI_FRAME_ASSUME_WITTYPI": "1",
    }
    subprocess.run([str(SCRIPT), "--apply"], capture_output=True, env=assumed, check=False)  # noqa: S603

    run(bare_config, "--revert")

    assert "witty-txd" not in bare_config.read_text()
