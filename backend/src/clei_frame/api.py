"""The HTTP API, built against `api/openapi.yaml`.

Starlette rather than FastAPI, because importing FastAPI costs fifteen seconds
on a Zero W and the frame is used in short windows (decision T1). The cost is
that the spec is written by hand and checked by tests, which is the trade this
project made deliberately.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from clei_frame import __version__
from clei_frame.control import CommandError, FrameService
from clei_frame.http_auth import PairingWindow, TokenStore
from clei_frame.net.secrets import SecretBox, SecretError
from clei_frame.net.wifi import WifiError
from clei_frame.storage import Client

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 40 * 1024 * 1024
API_VERSION = 1

# The transport is plain HTTP on the LAN; the token is the credential.
AUTHORIZATION = "authorization"


def _discard(path: Path) -> None:
    """Remove a temporary file. Kept sync: a single unlink is not worth a thread."""
    path.unlink(missing_ok=True)


def problem(status: int, title: str, detail: str = "") -> JSONResponse:
    """An RFC 9457 problem detail, as the spec promises."""
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": title,
        "status": status,
    }
    if detail:
        body["detail"] = detail
    return JSONResponse(body, status_code=status, media_type="application/problem+json")


def json_result(payload: dict[str, Any], status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status)


class Api:
    """The HTTP surface. One instance, many requests."""

    def __init__(
        self,
        service: FrameService,
        tokens: TokenStore,
        pairing: PairingWindow,
        on_paired: object | None = None,
        wifi: object | None = None,
        secrets: SecretBox | None = None,
    ) -> None:
        self.service = service
        self.tokens = tokens
        self.pairing = pairing
        self.on_paired = on_paired
        self.wifi_backend = wifi
        self.secrets = secrets or SecretBox()
        self.wifi_result: dict[str, Any] = {}
        self._wifi_task: asyncio.Task | None = None
        self.openapi_path = Path(__file__).resolve().parents[3] / "api" / "openapi.yaml"

    # -- helpers -----------------------------------------------------------

    def client_of(self, request: Request) -> Client | None:
        header = request.headers.get(AUTHORIZATION, "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        return self.tokens.lookup(token.strip())

    def require(self, request: Request) -> Client:
        client = self.client_of(request)
        if client is None:
            raise Unauthorized
        return client

    def settings_payload(self) -> dict[str, Any]:
        return self.service.settings.model_dump()

    # -- routes ------------------------------------------------------------

    async def info(self, request: Request) -> Response:
        """Unauthenticated by design: nothing here is private."""
        identity = self.service.identity
        return json_result(
            {
                "device_id": identity.uuid,
                "short_id": identity.short_id,
                "hostname": identity.hostname,
                "name": self.service.settings.frame.name,
                "version": __version__,
                "api_version": API_VERSION,
                "paired": self.tokens.any_paired(),
                "pairing_open": self.pairing.is_open(),
            }
        )

    async def pair(self, request: Request) -> Response:
        try:
            body = await request.json()
            code = str(body["code"])
            client_name = str(body.get("client_name", "device"))
        except (ValueError, KeyError, TypeError):
            return problem(400, "Malformed pairing request")

        if not self.pairing.verify(code):
            if not self.pairing.is_open():
                return problem(
                    429, "Pairing window closed", "Press a button on the frame to try again."
                )
            return problem(403, "Wrong code")

        token, client = self.tokens.issue(client_name)
        # A successful pairing closes the window and clears the code from the
        # panel, so it cannot be read off later.
        self.pairing.closed = True
        await self.service.clear_pairing_screen()
        if self.on_paired is not None:
            await self.on_paired()
        return json_result(
            {
                "token": token,
                "client_id": client.id,
                # The app seals the Wi-Fi passphrase to this key.
                "key": self.secrets.public_key_b64(),
            }
        )

    async def clients(self, request: Request) -> Response:
        self.require(request)
        return json_result(
            {
                "clients": [
                    {
                        "id": client.id,
                        "name": client.name,
                        "created_at": _iso(client.created_at),
                        "last_seen_at": _iso(client.last_seen_at) if client.last_seen_at else None,
                    }
                    for client in self.tokens.clients()
                ]
            }
        )

    async def revoke_client(self, request: Request) -> Response:
        self.require(request)
        if not self.tokens.revoke(request.path_params["client_id"]):
            return problem(404, "No such client")
        return Response(status_code=204)

    async def status(self, request: Request) -> Response:
        self.require(request)
        status = self.service.status()
        status["state"] = "awake"
        status["wifi"] = {"connected": False, "ssid": "", "address": "", "signal": 0}
        return json_result(status)

    async def photos(self, request: Request) -> Response:
        self.require(request)
        if request.method == "GET":
            return json_result(self.service.list_photos())

        length = int(request.headers.get("content-length", "0") or 0)
        if length > MAX_UPLOAD_BYTES:
            return problem(413, "Image too large", f"limit is {MAX_UPLOAD_BYTES} bytes")

        content_type = request.headers.get("content-type", "")

        # Two shapes for the same thing: a raw image body (what the app and the
        # Bluetooth tunnel send) and multipart (what a person with curl or an
        # API client reaches for).
        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("file")
            if upload is None or not hasattr(upload, "read"):
                return problem(400, "Multipart body needs a 'file' part")
            body = await upload.read()
            title = str(form.get("title", ""))
            suffix = _suffix_for(getattr(upload, "content_type", "") or "")
        else:
            body = await request.body()
            title = request.headers.get("x-clei-title", "")
            suffix = _suffix_for(content_type)

        if not body:
            return problem(400, "Empty body")
        if len(body) > MAX_UPLOAD_BYTES:
            return problem(413, "Image too large")

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(body)
            temporary = Path(handle.name)

        try:
            result = await self.service.add_photo(str(temporary), title=title)
        except CommandError as error:
            return problem(400, "Could not add the photo", str(error))
        finally:
            _discard(temporary)

        return json_result(result, status=201)

    async def photo(self, request: Request) -> Response:
        self.require(request)
        photo_id = request.path_params["photo_id"]

        if request.method == "PATCH":
            try:
                body = await request.json()
                title = str(body["title"])
            except (ValueError, KeyError, TypeError):
                return problem(400, "Malformed request")
            photo = self.service.rename_photo(photo_id, title)
            return json_result(photo) if photo else problem(404, "No such photo")

        if request.method == "DELETE":
            if not self.service.delete_photo_now(photo_id):
                return problem(404, "No such photo")
            return Response(status_code=204)

        photo = self.service.photo_payload(photo_id)
        return json_result(photo) if photo else problem(404, "No such photo")

    async def photo_image(self, request: Request) -> Response:
        self.require(request)
        photo = self.service.library.photo(request.path_params["photo_id"])
        if photo is None:
            return problem(404, "No such photo")

        path = (
            self.service.library.thumbnail_path(photo)
            if request.path_params["kind"] == "thumbnail"
            else self.service.library.rendered_path(photo)
        )
        try:
            return Response(path.read_bytes(), media_type="image/png")
        except OSError:
            return problem(404, "Image file is missing")

    async def reorder(self, request: Request) -> Response:
        self.require(request)
        try:
            body = await request.json()
            ids = [str(entry) for entry in body["ids"]]
        except (ValueError, KeyError, TypeError):
            return problem(400, "Malformed request")
        try:
            self.service.reorder_photos(ids)
        except ValueError as error:
            return problem(400, "Bad order", str(error))
        return Response(status_code=204)

    async def display(self, request: Request) -> Response:
        self.require(request)
        current = self.service.library.current()
        return json_result(
            {
                "size": list(self.service.display.size),
                "busy": self.service.worker.busy,
                "current": self.service.photo_payload(current.id) if current else None,
            }
        )

    async def show(self, request: Request) -> Response:
        self.require(request)
        try:
            body = await request.json()
            photo_id = str(body["photo_id"])
        except (ValueError, KeyError, TypeError):
            return problem(400, "Malformed request")
        try:
            result = await self.service.show(photo_id)
        except CommandError as error:
            return problem(404, "No such photo", str(error))
        return json_result(
            {"id": photo_id, "state": "done", "kind": "refresh"} | result, status=202
        )

    async def _step(self, request: Request, direction: int) -> Response:
        self.require(request)
        try:
            result = await self.service.step(direction)
        except CommandError as error:
            return problem(409, "Nothing to show", str(error))
        return json_result({"state": "done", "kind": "refresh"} | result, status=202)

    async def next_photo(self, request: Request) -> Response:
        return await self._step(request, 1)

    async def previous_photo(self, request: Request) -> Response:
        return await self._step(request, -1)

    async def settings(self, request: Request) -> Response:
        self.require(request)
        if request.method == "GET":
            return json_result(self.settings_payload())

        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise TypeError
        except (ValueError, TypeError):
            return problem(400, "Malformed request")

        try:
            updated = self.service.update_settings(body)
        except CommandError as error:
            return problem(422, "Invalid settings", str(error))
        return json_result(updated)

    async def power_off(self, request: Request) -> Response:
        self.require(request)
        result = await self.service.request_power_off()
        if not result.get("powered_off"):
            return problem(
                409, "Cannot power off", result.get("reason", "no power control on this frame")
            )
        return json_result({"shutting_down": True}, status=202)

    async def keep_awake(self, request: Request) -> Response:
        self.require(request)
        try:
            body = await request.json()
            seconds = int(body["seconds"])
        except (ValueError, KeyError, TypeError):
            return problem(400, "Malformed request")
        until = self.service.hold_awake(seconds)
        return json_result({"until": _iso(until)})

    async def logs(self, request: Request) -> Response:
        self.require(request)
        try:
            limit = int(request.query_params.get("limit", "100"))
        except ValueError:
            limit = 100
        return json_result({"lines": self.service.log_lines(max(1, min(limit, 500)))})

    async def wifi(self, request: Request) -> Response:
        self.require(request)
        if self.wifi_backend is None:
            return problem(409, "No Wi-Fi backend", "this frame has no Wi-Fi to manage")

        if request.method == "GET":
            status = self.wifi_backend.status()
            return json_result(
                {
                    "connected": status.connected,
                    "ssid": status.ssid,
                    "address": status.address,
                    "signal": status.signal,
                    "last_result": self.wifi_result,
                }
            )

        try:
            body = await request.json()
            ssid = str(body["ssid"]).strip()
            sealed = str(body["password"])
            country = str(body.get("country", ""))
        except (ValueError, KeyError, TypeError):
            return problem(400, "Malformed request")

        if not ssid:
            return problem(400, "Missing SSID")

        try:
            password = self.secrets.open(sealed)
        except SecretError:
            return problem(
                400,
                "Password is not sealed",
                "encrypt it to the key from POST /v1/pairing",
            )

        # Held on the instance: a bare create_task can be garbage collected.
        self._wifi_task = asyncio.create_task(self._apply_wifi(ssid, password, country))
        return json_result({"state": "applying", "kind": "wifi"}, status=202)

    async def _apply_wifi(self, ssid: str, password: str, country: str) -> None:
        """Apply in the background: the interface usually drops mid-request."""
        if self.wifi_backend is None:
            return
        try:
            await asyncio.to_thread(self.wifi_backend.apply, ssid, password, country)
        except WifiError as error:
            logger.warning("Wi-Fi change rolled back: %s", error)
            self.wifi_result = {"ok": False, "ssid": ssid, "detail": str(error)}
        except Exception as error:
            logger.exception("Wi-Fi change failed")
            self.wifi_result = {"ok": False, "ssid": ssid, "detail": str(error)}
        else:
            logger.info("joined Wi-Fi %s", ssid)
            self.wifi_result = {"ok": True, "ssid": ssid}

    async def wifi_networks(self, request: Request) -> Response:
        self.require(request)
        if self.wifi_backend is None:
            return problem(409, "No Wi-Fi backend", "this frame has no Wi-Fi to manage")
        networks = await asyncio.to_thread(self.wifi_backend.scan)
        return json_result(
            {
                "networks": [
                    {"ssid": network.ssid, "signal": network.signal, "secured": network.secured}
                    for network in networks
                ]
            }
        )

    # -- wiring ------------------------------------------------------------

    def starlette(self) -> Starlette:
        routes = [
            Route("/v1/info", self.info, methods=["GET"]),
            Route("/v1/pairing", self.pair, methods=["POST"]),
            Route("/v1/clients", self.clients, methods=["GET"]),
            Route("/v1/clients/{client_id}", self.revoke_client, methods=["DELETE"]),
            Route("/v1/status", self.status, methods=["GET"]),
            Route("/v1/photos", self.photos, methods=["GET", "POST"]),
            Route("/v1/photos/order", self.reorder, methods=["PUT"]),
            Route("/v1/photos/{photo_id}", self.photo, methods=["GET", "PATCH", "DELETE"]),
            Route("/v1/photos/{photo_id}/{kind}", self.photo_image, methods=["GET"]),
            Route("/v1/display", self.display, methods=["GET"]),
            Route("/v1/display/show", self.show, methods=["POST"]),
            Route("/v1/display/next", self.next_photo, methods=["POST"]),
            Route("/v1/display/previous", self.previous_photo, methods=["POST"]),
            Route("/v1/settings", self.settings, methods=["GET", "PATCH"]),
            Route("/v1/power/off", self.power_off, methods=["POST"]),
            Route("/v1/power/keep-awake", self.keep_awake, methods=["POST"]),
            Route("/v1/wifi", self.wifi, methods=["GET", "PUT"]),
            Route("/v1/wifi/networks", self.wifi_networks, methods=["GET"]),
            Route("/v1/logs", self.logs, methods=["GET"]),
        ]
        app = Starlette(routes=routes)
        app.add_exception_handler(Unauthorized, _unauthorized_handler)
        return app


class Unauthorized(Exception):
    """Raised by handlers that need a token the request did not carry."""


async def _unauthorized_handler(request: Request, exc: Exception) -> Response:
    return problem(401, "Not paired", "Send a bearer token from POST /v1/pairing.")


def _iso(timestamp: float | None) -> str:
    if not timestamp:
        return ""
    from datetime import UTC, datetime

    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def _suffix_for(content_type: str) -> str:
    return {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "application/octet-stream": ".jpg",
    }.get(content_type.split(";")[0].strip().lower(), ".jpg")
