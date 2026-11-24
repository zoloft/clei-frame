"""Framing and the tunnel, without a radio.

The framing tests read `api/ble-test-vectors.json`, which the Kotlin app will
also use: if the two implementations disagree, one of them is wrong and the
vectors are how we find out which.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest
import pytest_asyncio

from clei_frame.ble import framing
from clei_frame.ble.framing import FramingError, Reassembler
from clei_frame.ble.tunnel import BleTunnel
from clei_frame.config import Settings
from clei_frame.control import FrameService
from clei_frame.domain.jobs import Worker
from clei_frame.domain.library import Library, LibrarySettings
from clei_frame.http_auth import PairingWindow, TokenStore
from clei_frame.hw.display import SimulatorDisplay
from clei_frame.identity import Identity
from clei_frame.paths import Paths
from clei_frame.storage import Storage

VECTORS = Path(__file__).resolve().parent.parent.parent / "api" / "ble-test-vectors.json"


def load_vectors() -> dict:
    return json.loads(VECTORS.read_text())


# -- framing ---------------------------------------------------------------


def test_vectors_match_the_python_implementation() -> None:
    for vector in load_vectors()["vectors"]:
        encoded = framing.encode(vector["message"])
        assert encoded.hex() == vector["frame_hex"], vector["name"]
        assert framing.decode_payload(encoded[2:]) == vector["message"]


def test_limits_match_the_documented_protocol() -> None:
    limits = load_vectors()["limits"]
    assert limits["max_message_bytes"] == framing.MAX_MESSAGE
    assert limits["default_mtu"] == framing.DEFAULT_MTU


def test_a_frame_round_trips_through_chunks() -> None:
    message = {"command": "status", "args": {"padding": "x" * 50}}
    frame = framing.encode(message)

    pieces = list(framing.split(frame, mtu=23))
    assert len(pieces) > 1
    assert all(len(piece) <= framing.chunk_size(23) for piece in pieces)

    reassembler = Reassembler()
    messages = []
    for piece in pieces:
        messages += reassembler.feed(piece)
    assert messages == [message]


def test_chunking_matches_the_shared_expectation() -> None:
    expected = load_vectors()["chunking"]
    frame = b"\x00" * expected["frame_length"]
    pieces = list(framing.split(frame, mtu=expected["mtu"]))

    assert len(pieces) == expected["writes"]
    assert len(pieces[0]) == expected["bytes_per_write"]


def test_partial_writes_are_buffered() -> None:
    frame = framing.encode({"command": "status", "args": {}})
    reassembler = Reassembler()

    assert reassembler.feed(frame[:3]) == []
    assert reassembler.feed(frame[3:]) == [{"command": "status", "args": {}}]
    assert reassembler.waiting_for is None


def test_two_messages_in_one_write_are_both_returned() -> None:
    frame = framing.encode({"a": 1}) + framing.encode({"b": 2})
    assert Reassembler().feed(frame) == [{"a": 1}, {"b": 2}]


def test_an_oversized_declared_length_is_refused() -> None:
    reassembler = Reassembler(limit=10)
    with pytest.raises(FramingError, match="exceeds the limit"):
        reassembler.feed(b"\xff\x7f")


def test_garbage_payload_is_refused() -> None:
    with pytest.raises(FramingError, match="not JSON"):
        framing.decode_payload(b"\xff\xfe")


def test_a_message_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(FramingError, match="JSON object"):
        framing.decode_payload(b"[1,2,3]")


def test_too_large_a_message_is_refused() -> None:
    with pytest.raises(FramingError, match="limit"):
        framing.encode({"x": "y" * framing.MAX_MESSAGE})


# -- the tunnel ------------------------------------------------------------


@pytest_asyncio.fixture
async def tunnel(tmp_path: Path):
    paths = Paths(root=tmp_path)
    paths.create_directories()
    storage = Storage(paths.database)
    display = SimulatorDisplay(tmp_path / "frames")
    worker = Worker()
    await worker.start()

    service = FrameService(
        paths=paths,
        storage=storage,
        library=Library(storage, paths, LibrarySettings(size=display.size, tone=0.5, fit="cover")),
        display=display,
        worker=worker,
        settings=Settings(),
        identity=Identity.from_uuid("1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"),
    )
    pairing = PairingWindow(code="123456")
    tokens = TokenStore(storage)
    service.pairing = pairing
    service.tokens = tokens

    yield BleTunnel(service, tokens, staging=tmp_path / "staging"), pairing, service

    await worker.stop()
    storage.close()


async def call(tunnel: BleTunnel, message: dict) -> dict:
    answer = await tunnel.feed(framing.encode(message))
    assert answer is not None
    return framing.decode_payload(answer[2:])


@pytest.mark.asyncio
async def test_a_command_without_a_token_is_refused(tunnel) -> None:
    board, _pairing, _service = tunnel
    answer = await call(board, {"command": "status", "args": {}})

    assert answer["ok"] is False
    assert answer["code"] == "unauthorised"


@pytest.mark.asyncio
async def test_pairing_over_bluetooth_issues_a_token(tunnel) -> None:
    board, pairing, _service = tunnel

    answer = await call(
        board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
    )

    assert answer["ok"] is True
    assert answer["result"]["token"]


@pytest.mark.asyncio
async def test_a_wrong_code_does_not_pair(tunnel) -> None:
    board, pairing, _service = tunnel
    wrong = "000000" if pairing.code != "000000" else "111111"

    answer = await call(board, {"command": "pair", "args": {"code": wrong, "client_name": "phone"}})

    assert answer["ok"] is False


@pytest.mark.asyncio
async def test_a_paired_client_can_run_commands(tunnel) -> None:
    board, pairing, _service = tunnel
    paired = await call(
        board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
    )
    token = paired["result"]["token"]

    status = await call(board, {"token": token, "command": "status", "args": {}})

    assert status["ok"] is True
    assert status["result"]["photos"]["count"] == 0

    listing = await call(board, {"token": token, "command": "photos.list", "args": {}})
    assert listing["result"]["photos"] == []


@pytest.mark.asyncio
async def test_an_upload_in_chunks_ends_up_in_the_library(tunnel, tmp_path: Path) -> None:
    board, pairing, _service = tunnel
    paired = await call(
        board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
    )
    token = paired["result"]["token"]

    from PIL import Image

    image = Path(tmp_path / "photo.jpg")
    Image.new("RGB", (800, 600), (10, 120, 60)).save(image)
    # Read on a worker: this test is async and the file is small, but the
    # pattern is the one the daemon uses for real uploads.
    import asyncio

    data = await asyncio.to_thread(image.read_bytes)
    digest = hashlib.sha256(data).hexdigest()

    begin = await call(
        board,
        {
            "token": token,
            "command": "upload.begin",
            "args": {"size": len(data), "sha256": digest, "title": "BLE"},
        },
    )
    upload_id = begin["result"]["upload_id"]

    offset = 0
    while offset < len(data):
        chunk = data[offset : offset + 400]
        answer = await call(
            board,
            {
                "token": token,
                "command": "upload.chunk",
                "args": {
                    "upload_id": upload_id,
                    "offset": offset,
                    "data": base64.b64encode(chunk).decode(),
                },
            },
        )
        assert answer["ok"] is True, answer
        offset = answer["result"]["received"]

    committed = await call(
        board, {"token": token, "command": "upload.commit", "args": {"upload_id": upload_id}}
    )

    assert committed["ok"] is True
    assert committed["result"]["photo"]["title"] == "BLE"
    assert committed["result"]["photo"]["width"] == 1600


@pytest.mark.asyncio
async def test_a_chunk_out_of_order_is_refused(tunnel) -> None:
    board, pairing, _service = tunnel
    token = (
        await call(
            board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
        )
    )["result"]["token"]
    begin = await call(
        board,
        {
            "token": token,
            "command": "upload.begin",
            "args": {"size": 100, "sha256": "", "title": ""},
        },
    )
    upload_id = begin["result"]["upload_id"]

    answer = await call(
        board,
        {
            "token": token,
            "command": "upload.chunk",
            "args": {
                "upload_id": upload_id,
                "offset": 10,
                "data": base64.b64encode(b"x" * 10).decode(),
            },
        },
    )

    assert answer["ok"] is False
    assert "expected offset 0" in answer["error"]


@pytest.mark.asyncio
async def test_upload_status_reports_progress(tunnel) -> None:
    board, pairing, _service = tunnel
    token = (
        await call(
            board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
        )
    )["result"]["token"]
    upload_id = (
        await call(
            board,
            {
                "token": token,
                "command": "upload.begin",
                "args": {"size": 50, "sha256": "", "title": ""},
            },
        )
    )["result"]["upload_id"]

    answer = await call(
        board, {"token": token, "command": "upload.status", "args": {"upload_id": upload_id}}
    )

    assert answer["result"] == {"upload_id": upload_id, "received": 0, "size": 50}


@pytest.mark.asyncio
async def test_a_reset_recovers_from_a_half_message(tunnel) -> None:
    """A dropped connection mid-frame must not poison the next one."""
    board, _pairing, _service = tunnel
    frame = framing.encode({"command": "status", "args": {}})

    assert await board.feed(frame[:5]) is None
    board.reset()

    # The next connection starts clean and its first message is understood.
    answer = await board.feed(framing.encode({"command": "pair", "args": {"code": "123456"}}))

    assert answer is not None
    assert framing.decode_payload(answer[2:])["ok"] is True


class FakeWifi:
    """Records what would be joined, and can refuse."""

    def __init__(self, fail: bool = False) -> None:
        self.applied: list[tuple[str, str, str]] = []
        self.fail = fail

    def status(self):
        from clei_frame.net.wifi import WifiStatus

        return WifiStatus(connected=False)

    def scan(self):
        from clei_frame.net.wifi import WifiNetwork

        return [WifiNetwork(ssid="home", signal=60, secured=True)]

    def apply(self, ssid: str, password: str, country: str = "") -> None:
        if self.fail:
            from clei_frame.net.wifi import WifiError

            raise WifiError("rolled back: network never came up")
        self.applied.append((ssid, password, country))


@pytest_asyncio.fixture
async def wifi_tunnel(tmp_path: Path):
    """A tunnel with a fake Wi-Fi backend and a real sealing key."""
    from clei_frame.net.secrets import SecretBox

    paths = Paths(root=tmp_path)
    paths.create_directories()
    storage = Storage(paths.database)
    display = SimulatorDisplay(tmp_path / "frames")
    worker = Worker()
    await worker.start()

    service = FrameService(
        paths=paths,
        storage=storage,
        library=Library(storage, paths, LibrarySettings(size=display.size, tone=0.5, fit="cover")),
        display=display,
        worker=worker,
        settings=Settings(),
        identity=Identity.from_uuid("1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"),
    )
    pairing = PairingWindow(code="654321")
    tokens = TokenStore(storage)
    secrets = SecretBox()
    wifi = FakeWifi()
    service.pairing = pairing
    service.tokens = tokens
    service.secrets = secrets
    service.wifi = wifi

    yield BleTunnel(service, tokens, staging=tmp_path / "staging"), pairing, secrets, wifi

    await worker.stop()
    storage.close()


async def pair_over_ble(board: BleTunnel, pairing: PairingWindow) -> str:
    answer = await call(
        board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
    )
    assert answer["ok"] is True, answer
    return answer["result"]["token"]


@pytest.mark.asyncio
async def test_pairing_returns_the_key_that_seals_a_wifi_password(wifi_tunnel) -> None:
    """The offline path: no HTTP anywhere, pairing itself must yield the key."""
    import base64

    from clei_frame.net.secrets import seal

    board, pairing, _secrets, wifi = wifi_tunnel
    answer = await call(
        board, {"command": "pair", "args": {"code": pairing.code, "client_name": "phone"}}
    )
    assert answer["ok"] is True, answer

    key = base64.b64decode(answer["result"]["key"])
    joined = await call(
        board,
        {
            "token": answer["result"]["token"],
            "command": "wifi.join",
            "args": {"ssid": "home", "password": seal(key, "hunter2"), "country": "DE"},
        },
    )

    assert joined["ok"] is True, joined
    assert wifi.applied == [("home", "hunter2", "DE")]


def test_the_info_characteristic_publishes_the_sealing_key() -> None:
    """An already paired client can seal later without pairing again."""
    import json

    from clei_frame.ble.server import BleServer
    from clei_frame.identity import Identity
    from clei_frame.net.secrets import SecretBox

    secrets = SecretBox()
    server = BleServer(
        object(),  # only the information payload is exercised
        Identity.from_uuid("1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"),
        name="eink-1a2b3c4d",
        paired=True,
        secrets=secrets,
    )

    payload = json.loads(server._information())

    assert payload["key"] == secrets.public_key_b64()
    assert payload["paired"] is True


@pytest.mark.asyncio
async def test_wifi_status_over_bluetooth(wifi_tunnel) -> None:
    board, pairing, _secrets, _wifi = wifi_tunnel
    token = await pair_over_ble(board, pairing)

    answer = await call(board, {"token": token, "command": "wifi.status", "args": {}})

    assert answer["ok"] is True
    assert answer["result"]["connected"] is False


@pytest.mark.asyncio
async def test_wifi_scan_over_bluetooth(wifi_tunnel) -> None:
    board, pairing, _secrets, _wifi = wifi_tunnel
    token = await pair_over_ble(board, pairing)

    answer = await call(board, {"token": token, "command": "wifi.scan", "args": {}})

    assert [network["ssid"] for network in answer["result"]["networks"]] == ["home"]


@pytest.mark.asyncio
async def test_a_sealed_password_provisions_the_frame_over_bluetooth(wifi_tunnel) -> None:
    """The whole point of the fallback: join Wi-Fi with no LAN at all."""
    from clei_frame.net.secrets import seal

    board, pairing, secrets, wifi = wifi_tunnel
    token = await pair_over_ble(board, pairing)
    sealed = seal(secrets.public_key_bytes(), "hunter2")

    answer = await call(
        board,
        {
            "token": token,
            "command": "wifi.join",
            "args": {"ssid": "home", "password": sealed, "country": "DE"},
        },
    )

    assert answer["ok"] is True, answer
    assert wifi.applied == [("home", "hunter2", "DE")]


@pytest.mark.asyncio
async def test_a_join_makes_the_frame_advertise_on_the_new_network(wifi_tunnel) -> None:
    """A frame that booted offline published nothing; joining must fix that."""
    from clei_frame.net.secrets import seal

    board, pairing, secrets, _wifi = wifi_tunnel
    token = await pair_over_ble(board, pairing)
    announced: list[str] = []

    async def announce() -> None:
        announced.append("again")

    board._service.on_network_changed = announce

    answer = await call(
        board,
        {
            "token": token,
            "command": "wifi.join",
            "args": {"ssid": "home", "password": seal(secrets.public_key_bytes(), "hunter2")},
        },
    )

    assert answer["ok"] is True, answer
    assert announced == ["again"]
    assert "address" in answer["result"]


@pytest.mark.asyncio
async def test_a_join_asks_for_the_time(wifi_tunnel) -> None:
    """A frame that booted offline still has the image's build time."""
    from clei_frame.net.clock import SimulatedClock
    from clei_frame.net.secrets import seal

    board, pairing, secrets, _wifi = wifi_tunnel
    board._service.clock = SimulatedClock()
    token = await pair_over_ble(board, pairing)

    await call(
        board,
        {
            "token": token,
            "command": "wifi.join",
            "args": {"ssid": "home", "password": seal(secrets.public_key_bytes(), "hunter2")},
        },
    )

    assert board._service.clock.syncs == 1


@pytest.mark.asyncio
async def test_the_clock_can_be_set_over_bluetooth(wifi_tunnel) -> None:
    """With no network at all, the app's clock is the only one there is."""
    from clei_frame.net.clock import SimulatedClock

    board, pairing, _secrets, _wifi = wifi_tunnel
    board._service.clock = SimulatedClock()
    token = await pair_over_ble(board, pairing)

    good = await call(
        board, {"token": token, "command": "time.set", "args": {"unix_time": 1_795_540_000}}
    )
    bad = await call(board, {"token": token, "command": "time.set", "args": {"unix_time": 12}})

    assert good == {"ok": True, "result": {"unix_time": 1_795_540_000}}
    assert bad["ok"] is False
    assert board._service.clock.set_to == 1_795_540_000.0


@pytest.mark.asyncio
async def test_a_plaintext_password_is_refused_over_bluetooth(wifi_tunnel) -> None:
    board, pairing, _secrets, wifi = wifi_tunnel
    token = await pair_over_ble(board, pairing)

    answer = await call(
        board,
        {"token": token, "command": "wifi.join", "args": {"ssid": "home", "password": "hunter2"}},
    )

    assert answer["ok"] is False
    assert "sealed" in answer["error"]
    assert wifi.applied == []


@pytest.mark.asyncio
async def test_a_failed_join_is_reported(wifi_tunnel) -> None:
    from clei_frame.net.secrets import seal

    board, pairing, secrets, wifi = wifi_tunnel
    wifi.fail = True
    token = await pair_over_ble(board, pairing)

    answer = await call(
        board,
        {
            "token": token,
            "command": "wifi.join",
            "args": {"ssid": "nowhere", "password": seal(secrets.public_key_bytes(), "x")},
        },
    )

    assert answer["ok"] is False
    assert "rolled back" in answer["error"]


def test_a_placeholder_adapter_is_not_used(tmp_path: Path) -> None:
    """Every board without firmware shares this address, so it names nothing."""
    from clei_frame.ble.server import controller_usable

    adapter = tmp_path / "sys" / "class" / "bluetooth" / "hci0"
    adapter.mkdir(parents=True)
    (adapter / "address").write_text("AA:AA:AA:AA:AA:AA\n")

    usable, address = controller_usable(tmp_path)

    assert usable is False
    assert address == "AA:AA:AA:AA:AA:AA"


def test_a_real_adapter_is_used(tmp_path: Path) -> None:
    from clei_frame.ble.server import controller_usable

    adapter = tmp_path / "sys" / "class" / "bluetooth" / "hci0"
    adapter.mkdir(parents=True)
    (adapter / "address").write_text("B8:27:EB:13:AC:30\n")

    assert controller_usable(tmp_path) == (True, "")


@pytest.mark.asyncio
async def test_logs_fit_one_bluetooth_message(wifi_tunnel) -> None:
    """With no network, the tunnel is the only way to learn why a join failed."""
    from clei_frame.ble import framing

    board, pairing, _secrets, _wifi = wifi_tunnel
    token = await pair_over_ble(board, pairing)

    class Buffer:
        def lines(self, limit: int = 100) -> list[str]:
            return [f"line {number} " + "x" * 200 for number in range(200)][-limit:]

    board._service.log_buffer = Buffer()

    answer = await call(board, {"token": token, "command": "logs", "args": {"limit": 200}})

    assert answer["ok"] is True
    lines = answer["result"]["lines"]
    assert lines[-1].startswith("line 199 "), "the newest line survives the trim"
    assert 1 < len(lines) < 200
    assert len(framing.encode(answer)) <= framing.MAX_MESSAGE
