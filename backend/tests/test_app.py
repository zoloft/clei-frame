"""The composition root, built in simulation.

Nothing else in the suite constructs `Frame`, which is how a wiring mistake
once reached CI as twelve refused connections instead of a traceback.
"""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
import pytest_asyncio

from clei_frame.app import Frame
from clei_frame.control import CommandError


@pytest_asyncio.fixture
async def frame(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CLEI_FRAME_ROOT", str(tmp_path))
    built = Frame(simulate=True, show_ready=False)
    await built.worker.start()
    yield built
    await built.worker.stop()
    built.display.close()
    built.storage.close()


@pytest.mark.asyncio
async def test_the_frame_is_wired_together(frame: Frame) -> None:
    service = frame.service

    assert service.wifi is frame.wifi
    assert service.secrets is frame.secrets
    assert service.clock is not None
    assert service.pairing is frame.pairing
    assert service.on_network_changed is not None
    assert service.power_board is False, "there is no Witty Pi on this machine"


@pytest.mark.asyncio
async def test_pressing_information_twice_shows_a_new_pairing_code(frame: Frame) -> None:
    """The way back for a paired frame that no device can reach any more."""
    frame.tokens.issue("a phone that was lost")
    frame.pairing.closed = True
    old_code = frame.pairing.code

    await frame._run_action("info")
    assert frame.pairing.is_open() is False, "one press only shows information"

    await frame._run_action("info")

    assert frame.pairing.is_open() is True
    assert frame.pairing.code != old_code


@pytest.mark.asyncio
async def test_another_button_between_the_two_presses_cancels_pairing(frame: Frame) -> None:
    frame.pairing.closed = True

    await frame._run_action("info")
    # The library is empty, so "next" has nothing to show; it still counts.
    with contextlib.suppress(CommandError):
        await frame._run_action("next")
    await frame._run_action("info")

    assert frame.pairing.is_open() is False
