"""The HTTP API, driven the way the app will drive it.

These are contract tests in the sense that matters: they assert the shapes the
OpenAPI document promises, including the two rules that are easy to break by
accident — everything but `/v1/info` and `/v1/pairing` requires a token, and
errors are problem details.

`httpx.ASGITransport` is used instead of Starlette's `TestClient` on purpose:
the service and its panel worker live on the test's event loop, and TestClient
would run the app on a second loop, which deadlocks the worker queue.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from PIL import Image

from clei_frame.api import Api
from clei_frame.config import Settings
from clei_frame.control import FrameService
from clei_frame.domain.jobs import Worker
from clei_frame.domain.library import Library, LibrarySettings
from clei_frame.http_auth import PairingWindow, TokenStore
from clei_frame.hw.display import SimulatorDisplay
from clei_frame.identity import Identity
from clei_frame.net.secrets import SecretBox, seal
from clei_frame.net.wifi import WifiNetwork, WifiStatus
from clei_frame.paths import Paths
from clei_frame.storage import Storage


class FakeWifi:
    """Records what would have been applied."""

    def __init__(self) -> None:
        self.applied: list[tuple[str, str, str]] = []
        self.fail = False

    def status(self):
        return WifiStatus(connected=True, ssid="home", address="192.168.1.71", signal=64)

    def scan(self):
        return [
            WifiNetwork(ssid="home", signal=64, secured=True),
            WifiNetwork(ssid="cafe", signal=30, secured=False),
        ]

    def apply(self, ssid: str, password: str, country: str = "") -> None:
        if self.fail:
            from clei_frame.net.wifi import WifiError

            raise WifiError("rolled back: network never came up")
        self.applied.append((ssid, password, country))


@pytest_asyncio.fixture
async def api(tmp_path: Path):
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
    pairing = PairingWindow()
    tokens = TokenStore(storage)
    wifi = FakeWifi()
    secrets = SecretBox()
    service.wifi = wifi
    service.secrets = secrets
    application = Api(service, tokens, pairing, secrets=secrets).starlette()

    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://frame") as client:
        yield client, service, pairing, tokens, wifi, secrets

    await worker.stop()
    storage.close()


def photo_bytes(colour: tuple[int, int, int] = (200, 60, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (900, 700), colour).save(buffer, format="JPEG")
    return buffer.getvalue()


async def pair(client: httpx.AsyncClient, pairing: PairingWindow) -> str:
    response = await client.post(
        "/v1/pairing", json={"code": pairing.code, "client_name": "pytest"}
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


async def authed(client: httpx.AsyncClient, pairing: PairingWindow) -> dict[str, str]:
    return {"Authorization": f"Bearer {await pair(client, pairing)}"}


@pytest.mark.asyncio
async def test_info_is_open_and_says_pairing_is_available(api) -> None:
    client = api[0]
    response = await client.get("/v1/info")

    assert response.status_code == 200
    body = response.json()
    assert body["short_id"] == "1a2b3c4d"
    assert body["api_version"] == 1
    assert body["paired"] is False
    assert body["pairing_open"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/v1/status"),
        ("get", "/v1/photos"),
        ("get", "/v1/settings"),
        ("get", "/v1/display"),
        ("post", "/v1/display/next"),
        ("get", "/v1/logs"),
    ],
)
async def test_everything_personal_needs_a_token(api, method: str, path: str) -> None:
    client = api[0]
    response = await getattr(client, method)(path)

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["title"] == "Not paired"


@pytest.mark.asyncio
async def test_a_bogus_token_is_refused(api) -> None:
    client = api[0]
    response = await client.get("/v1/status", headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_wrong_code_does_not_pair(api) -> None:
    client, _s, pairing, tokens = api[0], api[1], api[2], api[3]
    wrong = "000000" if pairing.code != "000000" else "111111"

    response = await client.post("/v1/pairing", json={"code": wrong, "client_name": "x"})

    assert response.status_code == 403
    assert tokens.any_paired() is False


@pytest.mark.asyncio
async def test_pairing_issues_a_working_token_and_closes_the_window(api) -> None:
    client, _s, pairing, tokens = api[0], api[1], api[2], api[3]

    token = await pair(client, pairing)

    assert tokens.any_paired() is True
    assert pairing.is_open() is False, "a used window must not accept another code"
    assert (
        await client.get("/v1/status", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 200


@pytest.mark.asyncio
async def test_the_window_closes_after_repeated_failures(api) -> None:
    client, pairing = api[0], api[2]
    wrong = "000000" if pairing.code != "000000" else "111111"

    for _ in range(pairing.max_attempts):
        await client.post("/v1/pairing", json={"code": wrong, "client_name": "x"})

    assert pairing.is_open() is False
    response = await client.post("/v1/pairing", json={"code": pairing.code, "client_name": "late"})
    assert response.status_code == 429


@pytest.mark.asyncio
async def test_a_token_can_be_revoked(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    clients = (await client.get("/v1/clients", headers=auth)).json()["clients"]
    assert len(clients) == 1

    assert (await client.delete(f"/v1/clients/{clients[0]['id']}", headers=auth)).status_code == 204
    assert (await client.get("/v1/status", headers=auth)).status_code == 401


@pytest.mark.asyncio
async def test_uploading_a_photo_stores_it_and_shows_it(api) -> None:
    client, service, pairing = api[0], api[1], api[2]
    auth = await authed(client, pairing)

    response = await client.post(
        "/v1/photos",
        content=photo_bytes(),
        headers={**auth, "Content-Type": "image/jpeg", "X-Clei-Title": "Sunset"},
    )

    assert response.status_code == 201, response.text
    photo = response.json()["photo"]
    assert photo["title"] == "Sunset"
    assert photo["width"] == 1600

    listing = (await client.get("/v1/photos", headers=auth)).json()["photos"]
    assert [entry["id"] for entry in listing] == [photo["id"]]
    assert (await client.get("/v1/status", headers=auth)).json()["photos"]["count"] == 1
    assert service.display.last_frame is not None, "the first photo should be drawn"

    preview = await client.get(f"/v1/photos/{photo['id']}/preview", headers=auth)
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/png"
    assert preview.content.startswith(b"\x89PNG")

    assert (
        await client.get(f"/v1/photos/{photo['id']}/thumbnail", headers=auth)
    ).status_code == 200


@pytest.mark.asyncio
async def test_duplicate_uploads_are_not_errors(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)
    payload = photo_bytes()

    first = await client.post(
        "/v1/photos", content=payload, headers={**auth, "Content-Type": "image/jpeg"}
    )
    second = await client.post(
        "/v1/photos", content=payload, headers={**auth, "Content-Type": "image/jpeg"}
    )

    assert first.json()["created"] is True
    assert second.json()["created"] is False
    assert first.json()["photo"]["id"] == second.json()["photo"]["id"]


@pytest.mark.asyncio
async def test_rename_and_delete(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)
    photo = (
        await client.post(
            "/v1/photos", content=photo_bytes(), headers={**auth, "Content-Type": "image/jpeg"}
        )
    ).json()["photo"]

    renamed = await client.patch(
        f"/v1/photos/{photo['id']}", json={"title": "Renamed"}, headers=auth
    )
    assert renamed.json()["title"] == "Renamed"

    assert (await client.delete(f"/v1/photos/{photo['id']}", headers=auth)).status_code == 204
    assert (await client.get(f"/v1/photos/{photo['id']}", headers=auth)).status_code == 404


@pytest.mark.asyncio
async def test_settings_can_be_read_and_changed(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    current = (await client.get("/v1/settings", headers=auth)).json()
    assert current["display"]["speed"] == "normal"

    updated = await client.patch("/v1/settings", json={"display.speed": "medium"}, headers=auth)
    assert updated.status_code == 200
    assert updated.json()["display"]["speed"] == "medium"


@pytest.mark.asyncio
async def test_invalid_settings_are_refused_without_being_stored(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    response = await client.patch("/v1/settings", json={"display.speed": "warp"}, headers=auth)
    assert response.status_code == 422
    assert (await client.get("/v1/settings", headers=auth)).json()["display"]["speed"] == "normal"


@pytest.mark.asyncio
async def test_wiring_settings_cannot_be_changed_remotely(api) -> None:
    """busy_pin and send_sysup describe the wiring, not a preference."""
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    for change in ({"display.busy_pin": 23}, {"power.send_sysup": True}):
        response = await client.patch("/v1/settings", json=change, headers=auth)
        assert response.status_code == 422, change


@pytest.mark.asyncio
async def test_status_does_not_claim_power_management_without_a_board(api) -> None:
    """No Witty Pi: the settings say yes, the frame must not."""
    client, _service, pairing, _tokens, _wifi, _secrets = api
    auth = await authed(client, pairing)

    body = (await client.get("/v1/status", headers=auth)).json()

    assert body["power"] == {
        "idle_seconds": 180,
        "managed": False,
        "board": False,
        "send_sysup": False,
    }


@pytest.mark.asyncio
async def test_a_board_without_sysup_still_cannot_cut_power(api) -> None:
    """Wired without GPIO17, the board can power on but not cut power."""
    client, service, pairing, _tokens, _wifi, _secrets = api
    service.power_board = True
    auth = await authed(client, pairing)

    body = (await client.get("/v1/status", headers=auth)).json()

    assert body["power"]["board"] is True
    assert body["power"]["managed"] is False
    assert body["power"]["send_sysup"] is False


@pytest.mark.asyncio
async def test_power_off_says_no_when_it_cannot_cut_power(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    response = await client.post("/v1/power/off", headers=auth)

    assert response.status_code == 409
    assert "Cannot power off" in response.json()["title"]


@pytest.mark.asyncio
async def test_keep_awake_returns_a_deadline(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    response = await client.post("/v1/power/keep-awake", json={"seconds": 60}, headers=auth)

    assert response.status_code == 200
    assert response.json()["until"].endswith("+00:00")


@pytest.mark.asyncio
async def test_unknown_photo_is_a_problem_detail(api) -> None:
    client, pairing = api[0], api[2]
    auth = await authed(client, pairing)

    response = await client.get("/v1/photos/does-not-exist", headers=auth)

    assert response.status_code == 404
    assert response.json()["status"] == 404


@pytest.mark.asyncio
async def test_wifi_status_comes_from_the_backend(api) -> None:
    client, _service, pairing, _tokens, _wifi, _secrets = api
    auth = await authed(client, pairing)

    body = (await client.get("/v1/wifi", headers=auth)).json()

    assert body["connected"] is True
    assert body["ssid"] == "home"
    assert body["address"] == "192.168.1.71"


@pytest.mark.asyncio
async def test_status_reports_the_real_wifi_state(api) -> None:
    """Found on the first flashed card: this block was a placeholder."""
    client, _service, pairing, _tokens, _wifi, _secrets = api
    auth = await authed(client, pairing)

    body = (await client.get("/v1/status", headers=auth)).json()

    assert body["wifi"] == {
        "connected": True,
        "ssid": "home",
        "address": "192.168.1.71",
        "signal": 64,
    }


@pytest.mark.asyncio
async def test_status_survives_a_wifi_backend_that_fails(api) -> None:
    client, _service, pairing, _tokens, wifi, _secrets = api
    auth = await authed(client, pairing)

    def broken():
        raise OSError("wpa_cli went away")

    wifi.status = broken

    response = await client.get("/v1/status", headers=auth)

    assert response.status_code == 200
    assert response.json()["wifi"]["connected"] is False


@pytest.mark.asyncio
async def test_the_clock_can_be_set(api) -> None:
    """The route was in the specification and missing from the server."""
    from clei_frame.net.clock import SimulatedClock

    client, service, pairing, _tokens, _wifi, _secrets = api
    service.clock = SimulatedClock()
    auth = await authed(client, pairing)

    response = await client.put("/v1/time", headers=auth, json={"unix_time": 1_795_540_000})

    assert response.status_code == 204
    assert service.clock.set_to == 1_795_540_000.0


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{"unix_time": 0}, {"unix_time": "soon"}, {}])
async def test_a_time_that_is_a_mistake_does_not_set_the_clock(api, body: dict) -> None:
    from clei_frame.net.clock import SimulatedClock

    client, service, pairing, _tokens, _wifi, _secrets = api
    service.clock = SimulatedClock()
    auth = await authed(client, pairing)

    response = await client.put("/v1/time", headers=auth, json=body)

    assert response.status_code == 400
    assert service.clock.set_to is None


@pytest.mark.asyncio
async def test_setting_the_clock_needs_a_token(api) -> None:
    client, _service, _pairing, _tokens, _wifi, _secrets = api

    response = await client.put("/v1/time", json={"unix_time": 1_795_540_000})

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_wifi_scan_lists_networks(api) -> None:
    client, _service, pairing, _tokens, _wifi, _secrets = api
    auth = await authed(client, pairing)

    networks = (await client.get("/v1/wifi/networks", headers=auth)).json()["networks"]

    assert [network["ssid"] for network in networks] == ["home", "cafe"]
    assert networks[1]["secured"] is False


@pytest.mark.asyncio
async def test_a_plaintext_password_is_refused(api) -> None:
    client, _service, pairing, _tokens, _wifi, _secrets = api
    auth = await authed(client, pairing)

    response = await client.put(
        "/v1/wifi", json={"ssid": "home", "password": "hunter2"}, headers=auth
    )

    assert response.status_code == 400
    assert "sealed" in response.json()["title"]


@pytest.mark.asyncio
async def test_a_sealed_password_is_opened_and_applied(api) -> None:
    import asyncio

    client, _service, pairing, _tokens, wifi, secrets = api
    auth = await authed(client, pairing)
    key = base64.b64decode(secrets.public_key_b64())

    response = await client.put(
        "/v1/wifi",
        json={"ssid": "home", "password": seal(key, "hunter2"), "country": "DE"},
        headers=auth,
    )

    assert response.status_code == 202
    for _ in range(50):
        if wifi.applied:
            break
        await asyncio.sleep(0.02)
    assert wifi.applied == [("home", "hunter2", "DE")]


@pytest.mark.asyncio
async def test_a_rolled_back_apply_is_reported(api) -> None:
    import asyncio

    client, _service, pairing, _tokens, wifi, secrets = api
    auth = await authed(client, pairing)
    wifi.fail = True

    await client.put(
        "/v1/wifi",
        json={"ssid": "nowhere", "password": seal(base64.b64decode(secrets.public_key_b64()), "x")},
        headers=auth,
    )

    for _ in range(50):
        if wifi.applied or api[1] is None:
            break
        await asyncio.sleep(0.02)
    # The failure is visible on the next status read.
    for _ in range(50):
        body = (await client.get("/v1/wifi", headers=auth)).json()
        if body.get("last_result"):
            break
        await asyncio.sleep(0.02)
    assert body["last_result"]["ok"] is False
    assert "rolled back" in body["last_result"]["detail"]


@pytest.mark.asyncio
async def test_multipart_upload_works_too(api) -> None:
    """A person with curl or Bruno sends multipart; the app sends a raw body.

    This test exists because the raw-body tests passed while the multipart path
    was broken by a missing runtime dependency (python-multipart).
    """
    client, _service, pairing, _tokens, _wifi, _secrets = api
    auth = await authed(client, pairing)

    response = await client.post(
        "/v1/photos",
        files={"file": ("sample.png", photo_bytes(), "image/png")},
        data={"title": "Multipart"},
        headers=auth,
    )

    assert response.status_code == 201, response.text
    assert response.json()["photo"]["title"] == "Multipart"
